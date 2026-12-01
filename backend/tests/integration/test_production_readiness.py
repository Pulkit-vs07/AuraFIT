import asyncio
import os
from unittest.mock import patch
from app.core.rate_limit import rate_limiter


def _register_and_auth(client, email: str, password: str = "StrongPass123!"):
    res = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert res.status_code == 201
    token = res.json()["access_token"]
    cookie = res.cookies.get("refresh_token")
    return token, cookie, {"Authorization": f"Bearer {token}"}


def test_security_headers_and_health_endpoints(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert health.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_readiness_db_failure_returns_503(client):
    class BrokenDB:
        async def command(self, *args, **kwargs):
            raise RuntimeError("DB down")

    from app.main import app
    from app.db.mongodb import get_database
    app.dependency_overrides[get_database] = lambda: BrokenDB()
    try:
        # Note: /ready calls get_database() directly; patch it in app.main
        with patch("app.main.get_database", return_value=BrokenDB()):
            res = client.get("/ready")
            assert res.status_code == 503
            assert res.json()["status"] == "not_ready"
    finally:
        app.dependency_overrides.clear()


def test_refresh_token_rotation_and_reuse_detection(client):
    _, first_cookie, _ = _register_and_auth(client, "rotate@example.com")
    assert first_cookie

    # First refresh succeeds and rotates cookie
    res1 = client.post("/api/v1/auth/refresh", cookies={"refresh_token": first_cookie})
    assert res1.status_code == 200
    second_cookie = res1.cookies.get("refresh_token")
    assert second_cookie and second_cookie != first_cookie

    # Reusing the old (already-rotated) refresh token fails and revokes active sessions
    res_reuse = client.post("/api/v1/auth/refresh", cookies={"refresh_token": first_cookie})
    assert res_reuse.status_code == 401

    # Even the second cookie is now revoked due to reuse detection
    res_after_reuse = client.post("/api/v1/auth/refresh", cookies={"refresh_token": second_cookie})
    assert res_after_reuse.status_code == 401


def test_logout_revokes_refresh_token(client):
    _, cookie, headers = _register_and_auth(client, "logout_rev@example.com")
    out = client.post("/api/v1/auth/logout", headers=headers, cookies={"refresh_token": cookie})
    assert out.status_code == 200

    res = client.post("/api/v1/auth/refresh", cookies={"refresh_token": cookie})
    assert res.status_code == 401


def test_cross_user_isolation_and_invalid_object_id(client):
    _, _, headers_a = _register_and_auth(client, "usera@example.com")
    _, _, headers_b = _register_and_auth(client, "userb@example.com")

    # User A creates a goal and a saved meal
    goal_res = client.post("/api/v1/goals", json={
        "title": "Run 5k",
        "goal_type": "improve_fitness",
        "start_date": "2026-12-01T00:00:00Z"
    }, headers=headers_a)
    assert goal_res.status_code in (200, 201)
    goal_id = goal_res.json()["id"]

    saved_res = client.post("/api/v1/nutrition/saved-meals", json={
        "meal_name": "A Oats",
        "meal_type": "breakfast",
        "serving_size": "1 bowl",
        "calories": 350,
        "protein_grams": 20,
        "carbohydrates_grams": 45,
        "fat_grams": 8,
        "fiber_grams": 6,
    }, headers=headers_a)
    assert saved_res.status_code == 201
    saved_id = saved_res.json()["id"]

    # User B cannot update/delete User A's goal or saved meal
    assert client.delete(f"/api/v1/goals/{goal_id}", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/nutrition/saved-meals/{saved_id}", headers=headers_b).status_code == 404

    # Invalid ObjectId on plans returns 400, not 500
    assert client.patch("/api/v1/plans/meals/not-an-id", json={"status": "accepted"}, headers=headers_a).status_code == 400
    assert client.post("/api/v1/plans/workouts/not-an-id/complete", headers=headers_a).status_code == 400


def test_meal_plan_recalculates_forged_totals(client):
    _, _, headers = _register_and_auth(client, "recalc@example.com")
    # Create profile first
    client.post("/api/v1/profile", json={
        "name": "Recalc User",
        "age": 28,
        "sex": "M",
        "height_cm": 175,
        "weight_kg": 75,
        "goal": "maintain_weight",
        "activity_level": "moderate",
        "training_experience": "intermediate",
        "preferred_workout_frequency": 4,
        "dietary_preference": "non_vegetarian"
    }, headers=headers)

    # Mock Gemini meal plan generation
    mock_plan = {
        "meals": [
            {"meal_type": "breakfast", "meal_name": "Eggs", "calories": 300, "protein": 24, "carbs": 5, "fats": 20, "fiber": 0, "ingredients": ["3 eggs"], "status": "generated"},
            {"meal_type": "lunch", "meal_name": "Chicken Bowl", "calories": 500, "protein": 40, "carbs": 50, "fats": 12, "fiber": 6, "ingredients": ["Chicken", "Rice"], "status": "generated"},
        ]
    }
    with patch("app.api.routes.plans.call_gemini_json", return_value=mock_plan):
        gen_res = client.post("/api/v1/plans/meals/generate?target_date=2026-12-01", headers=headers)
        assert gen_res.status_code == 200
        plan_id = gen_res.json()["id"]

    # Send forged totals (99999) in PATCH; backend must recalculate from meals (800 kcal)
    patch_res = client.patch(f"/api/v1/plans/meals/{plan_id}", json={
        "meals": mock_plan["meals"],
        "total_calories": 99999,
        "total_protein": 9999,
    }, headers=headers)
    assert patch_res.status_code == 200
    assert patch_res.json()["total_calories"] == 800
    assert patch_res.json()["total_protein"] == 64.0


def test_ai_error_sanitization_and_guidance_fallback(client):
    _, _, headers = _register_and_auth(client, "aifallback@example.com")

    # Gemini 429 quota error in AI chat must not leak raw exception details
    with patch("app.services.ai_service.settings.GEMINI_API_KEY", "fake-key-for-test"), \
         patch("app.services.ai_service.genai.Client") as mock_client:
        mock_client.return_value.models.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED: secret_internal_trace")
        res = client.post("/api/v1/ai/chat", json={"message": "Help me with macros"}, headers=headers)
        assert res.status_code == 200
        assert "secret_internal_trace" not in res.json()["message"]
        assert "quota" in res.json()["message"].lower()

    # Guidance endpoint safely falls back if Gemini times out
    with patch("app.api.routes.plans.call_gemini_json", side_effect=asyncio.TimeoutError()):
        g_res = client.post("/api/v1/plans/workouts/guidance", json={"exercise_name": "Squats"}, headers=headers)
        assert g_res.status_code == 200
        assert "starting_position" in g_res.json()
        assert "safety" in g_res.json()


def test_data_export_and_account_deletion(client):
    _, cookie, headers = _register_and_auth(client, "gdpr@example.com")
    client.post("/api/v1/profile", json={
        "name": "GDPR User",
        "age": 30,
        "sex": "F",
        "height_cm": 165,
        "weight_kg": 60,
        "goal": "maintain_weight",
        "activity_level": "moderate",
        "training_experience": "beginner",
        "preferred_workout_frequency": 3,
        "dietary_preference": "vegetarian"
    }, headers=headers)

    export_res = client.get("/api/v1/auth/me/export", headers=headers)
    assert export_res.status_code == 200
    data = export_res.json()
    assert data["account"]["email"] == "gdpr@example.com"
    assert "password_hash" not in data["account"]
    assert data["profile"]["name"] == "GDPR User"

    del_res = client.delete("/api/v1/auth/me", headers=headers)
    assert del_res.status_code == 200

    # Deleted user can no longer access /me or refresh
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.post("/api/v1/auth/refresh", cookies={"refresh_token": cookie}).status_code == 401


def test_refresh_csrf_rejects_disallowed_origin(client):
    _, cookie, _ = _register_and_auth(client, "csrf@example.com")
    bad = client.post(
        "/api/v1/auth/refresh",
        cookies={"refresh_token": cookie},
        headers={"Origin": "https://evil.example.com"},
    )
    assert bad.status_code == 403


def test_auth_rate_limiting_enforced(client):
    rate_limiter.reset()
    os.environ["ENFORCE_RATE_LIMIT_IN_TESTS"] = "1"
    try:
        for _ in range(20):
            client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrongpassword"})
        blocked = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrongpassword"})
        assert blocked.status_code == 429
    finally:
        os.environ.pop("ENFORCE_RATE_LIMIT_IN_TESTS", None)
        rate_limiter.reset()
