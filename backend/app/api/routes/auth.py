from datetime import datetime, timezone
import logging
from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from pymongo.errors import DuplicateKeyError
from bson import ObjectId

from app.models.domain import UserCreate, UserLogin, UserResponse, TokenResponse
from app.db.mongodb import get_database
from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    verify_token,
)
from app.api.dependencies import get_current_user

router = APIRouter()
logger = logging.getLogger("aurafit.auth")


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key="refresh_token",
        path="/",
        secure=settings.is_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
    )
    response.delete_cookie(
        key="refresh_token",
        path="/api/v1/auth",
        secure=settings.is_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
    )


def _verify_refresh_origin(request: Request) -> None:
    """Protect cookie-based /refresh against cross-site CSRF when SameSite=None is used."""
    origin = request.headers.get("origin")
    if origin:
        if origin not in settings.allowed_origins:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origin not allowed")
    elif settings.is_production:
        referer = request.headers.get("referer")
        if not referer or not any(referer.startswith(allowed) for allowed in settings.allowed_origins):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing or invalid origin")
def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.delete_cookie(
        key="refresh_token",
        path="/api/v1/auth",
        secure=settings.is_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.is_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )


def _serialize_export_doc(doc: dict) -> dict:
    out = {}
    for k, v in doc.items():
        if k == "_id":
            out["id"] = str(v)
        elif k in ("password_hash",):
            continue
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, ObjectId):
            out[k] = str(v)
        elif isinstance(v, list):
            out[k] = [_serialize_export_doc(i) if isinstance(i, dict) else i for i in v]
        elif isinstance(v, dict):
            out[k] = _serialize_export_doc(v)
        else:
            out[k] = v
    return out


async def _issue_session_tokens(user_id: str, db, response: Response) -> dict:
    access_token = create_access_token(user_id)
    refresh_token, jti, expires_at = create_refresh_token(user_id)
    await db.refresh_tokens.insert_one({
        "jti": jti,
        "user_id": user_id,
        "expires_at": expires_at,
        "revoked": False,
        "created_at": datetime.now(timezone.utc),
    })
    _set_refresh_cookie(response, refresh_token)
    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(user: UserCreate, request: Request, response: Response, db=Depends(get_database)):
    rate_limiter.check(
        f"auth:register:{_client_ip(request)}",
        max_requests=settings.AUTH_RATE_LIMIT_PER_MINUTE,
        detail="Too many registration attempts. Please try again later.",
    )
    normalized_email = user.email.lower().strip()
    hashed_password = get_password_hash(user.password)
    now = datetime.now(timezone.utc)
    user_doc = {
        "email": normalized_email,
        "password_hash": hashed_password,
        "role": "user",
        "created_at": now,
        "updated_at": now,
    }

    try:
        result = await db.users.insert_one(user_doc)
        user_id = str(result.inserted_id)
        return await _issue_session_tokens(user_id, db, response)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )


@router.post("/login", response_model=TokenResponse)
async def login(user_credentials: UserLogin, request: Request, response: Response, db=Depends(get_database)):
    normalized_email = user_credentials.email.lower().strip()
    client_ip = _client_ip(request)
    rate_limiter.check(
        f"auth:login:{client_ip}:{normalized_email}",
        max_requests=settings.AUTH_RATE_LIMIT_PER_MINUTE,
        detail="Too many login attempts. Please wait a minute before trying again.",
    )

    user = await db.users.find_one({"email": normalized_email})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if not verify_password(user_credentials.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = str(user["_id"])
    return await _issue_session_tokens(user_id, db, response)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(request: Request, response: Response, db=Depends(get_database)):
    _verify_refresh_origin(request)
    rate_limiter.check(
        f"auth:refresh:{_client_ip(request)}",
        max_requests=settings.AUTH_RATE_LIMIT_PER_MINUTE * 2,
        detail="Too many token refresh requests.",
    )
    token = request.cookies.get("refresh_token")
    if not token:
        logger.warning("Refresh rejected: cookie missing (origin=%s)", request.headers.get("origin"))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token missing")

    payload = verify_token(token, "refresh")
    if not payload:
        logger.warning("Refresh rejected: invalid JWT")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    user_id = payload.get("sub")
    jti = payload.get("jti")
    if not user_id or not ObjectId.is_valid(user_id) or not jti:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    stored_token = await db.refresh_tokens.find_one({"jti": jti, "user_id": user_id})
    if not stored_token or stored_token.get("revoked"):
        # Token reuse or unknown token: revoke all active sessions for this user
        await db.refresh_tokens.update_many(
            {"user_id": user_id, "revoked": False},
            {"$set": {"revoked": True, "revoked_at": datetime.now(timezone.utc)}},
        )
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token revoked or invalid")

    user = await db.users.find_one({"_id": ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    # Rotate: atomically revoke the used refresh token and issue a fresh pair
    await db.refresh_tokens.update_one(
        {"_id": stored_token["_id"]},
        {"$set": {"revoked": True, "revoked_at": datetime.now(timezone.utc)}},
    )
    return await _issue_session_tokens(user_id, db, response)


@router.post("/logout")
async def logout(request: Request, response: Response, current_user=Depends(get_current_user), db=Depends(get_database)):
    token = request.cookies.get("refresh_token")
    if token:
        payload = verify_token(token, "refresh")
        if payload and payload.get("jti"):
            await db.refresh_tokens.update_one(
                {"jti": payload["jti"], "user_id": str(current_user["_id"])},
                {"$set": {"revoked": True, "revoked_at": datetime.now(timezone.utc)}},
            )
    _clear_refresh_cookie(response)
    return {"status": "success", "message": "Logged out"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user=Depends(get_current_user)):
    return {
        "id": str(current_user["_id"]),
        "email": current_user["email"],
        "role": current_user["role"],
        "created_at": current_user["created_at"],
    }


@router.get("/me/export")
async def export_personal_data(current_user=Depends(get_current_user), db=Depends(get_database)):
    user_id = str(current_user["_id"])
    obj_id = current_user["_id"]

    profile = await db.profiles.find_one({"user_id": user_id})
    meals = await db.meals.find({"user_id": {"$in": [user_id, obj_id]}}).to_list(length=5000)
    saved_meals = await db.saved_meals.find({"user_id": user_id}).to_list(length=1000)
    workouts = await db.workouts.find({"user_id": user_id}).to_list(length=5000)
    goals = await db.goals.find({"user_id": user_id}).to_list(length=500)
    measurements = await db.measurements.find({"user_id": user_id}).to_list(length=2000)
    achievements = await db.achievements.find({"user_id": user_id}).to_list(length=500)
    fitness_plans = await db.fitness_plans.find({"user_id": user_id}).to_list(length=200)
    workout_plans = await db.workout_plans.find({"user_id": user_id}).to_list(length=500)
    meal_plans = await db.meal_plans.find({"user_id": user_id}).to_list(length=500)
    ai_conversations = await db.ai_conversations.find({"user_id": user_id}).to_list(length=500)

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": _serialize_export_doc(current_user),
        "profile": _serialize_export_doc(profile) if profile else None,
        "meals": [_serialize_export_doc(m) for m in meals],
        "saved_meals": [_serialize_export_doc(m) for m in saved_meals],
        "workouts": [_serialize_export_doc(w) for w in workouts],
        "goals": [_serialize_export_doc(g) for g in goals],
        "measurements": [_serialize_export_doc(m) for m in measurements],
        "achievements": [_serialize_export_doc(a) for a in achievements],
        "fitness_plans": [_serialize_export_doc(p) for p in fitness_plans],
        "workout_plans": [_serialize_export_doc(p) for p in workout_plans],
        "meal_plans": [_serialize_export_doc(p) for p in meal_plans],
        "ai_conversations": [_serialize_export_doc(c) for c in ai_conversations],
    }


@router.delete("/me", status_code=status.HTTP_200_OK)
async def delete_account(response: Response, current_user=Depends(get_current_user), db=Depends(get_database)):
    user_id = str(current_user["_id"])
    obj_id = current_user["_id"]

    await db.profiles.delete_many({"user_id": user_id})
    await db.meals.delete_many({"user_id": {"$in": [user_id, obj_id]}})
    await db.saved_meals.delete_many({"user_id": user_id})
    await db.workouts.delete_many({"user_id": user_id})
    await db.goals.delete_many({"user_id": user_id})
    await db.measurements.delete_many({"user_id": user_id})
    await db.achievements.delete_many({"user_id": user_id})
    await db.fitness_plans.delete_many({"user_id": user_id})
    await db.workout_plans.delete_many({"user_id": user_id})
    await db.meal_plans.delete_many({"user_id": user_id})
    await db.ai_conversations.delete_many({"user_id": user_id})
    await db.refresh_tokens.delete_many({"user_id": user_id})
    await db.users.delete_one({"_id": obj_id})

    _clear_refresh_cookie(response)
    return {"status": "success", "message": "Account and all associated data deleted"}
