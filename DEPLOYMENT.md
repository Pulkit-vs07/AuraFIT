# AuraFIT Production Deployment, Rollback & Backup Guide

## 1. Prerequisites (Vercel + Railway + MongoDB Atlas)
- **HTTPS / TLS**: Vercel and Railway terminate TLS automatically before traffic reaches FastAPI (`--proxy-headers`). `COOKIE_SECURE=true` requires HTTPS.
- **Cross-Origin Cookies**: When hosting the frontend on Vercel (`*.vercel.app`) and the backend on Railway (`*.up.railway.app`), they are cross-site origins. Set `COOKIE_SAMESITE=none` and `COOKIE_SECURE=true`. `/api/v1/auth/refresh` enforces `Origin`/`Referer` validation against `CORS_ORIGINS` in production.
- **MongoDB Atlas**:
  - Create a dedicated database user with `readWrite` permissions scoped **only** to the `aurafit` database (no `atlasAdmin` or cluster-wide roles).
  - **Network Access Note**: Standard Railway services do **not** have a static outbound IP by default (static outbound IPs require Railway Enterprise / dedicated static IP add-on or VPC peering). Do not assume a single fixed IP unless verified on your Railway plan; if using dynamic IPs, enforce strong Atlas credentials, TLS, and rotate credentials regularly, or upgrade to a static-IP egress plan before locking Atlas down to a single IP.
  - Enable Automated Continuous Cloud Backups in Atlas.
- **Rate Limiter Scaling Note**: The built-in `SlidingWindowRateLimiter` is in-memory per process; run `--workers 1` on a single Railway replica for consistent limits, or back it with Redis if scaling horizontally.

## 2. Environment Configuration
1. Copy `backend/.env.production.example` to your secret manager / host environment and set:
   - `ENVIRONMENT=production`
   - `JWT_SECRET_KEY` (64+ random characters: `python -c "import secrets; print(secrets.token_hex(32))"`)
   - `MONGODB_URI`, `MONGODB_DB_NAME=aurafit`
   - `FRONTEND_URL` and `CORS_ORIGINS` (exact `https://` origins, no trailing slash)
   - `COOKIE_SECURE=true` (and `COOKIE_SAMESITE=none` ONLY if frontend and API are on different registrable domains; keep `lax` if on the same domain/subdomain)
   - `GEMINI_API_KEY`
2. Set `VITE_API_URL=https://api.yourdomain.com/api/v1` when building the frontend.

## 3. Build & Startup
- **Backend**:
  ```bash
  cd backend
  uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --proxy-headers
  ```
  Or build/run `backend/Dockerfile` with `restart: unless-stopped` / platform auto-restart.
- **Frontend**:
  ```bash
  cd frontend
  npm ci
  VITE_API_URL=https://api.yourdomain.com/api/v1 npm run build
  ```
  Serve `frontend/dist` via CDN or `frontend/Dockerfile`.

## 4. Health & Readiness Verification
- Liveness: `GET https://api.yourdomain.com/health` -> `200 {"status": "healthy"}`
- Readiness: `GET https://api.yourdomain.com/ready` -> `200 {"status": "ready", "database": "connected"}` (returns `503` if MongoDB is unreachable)

## 5. Rollback Procedure
1. Tag every release image/commit (`git tag vX.Y.Z`).
2. If a deployment fails readiness or introduces a regression, redeploy the previous known-good container image or `git checkout vX.Y.Z-prev` and restart the service.
3. Because database changes in this release only add indexes and optional fields, application rollbacks are backward-compatible.

## 6. Backup & Restore
- **Automated**: Use MongoDB Atlas Cloud Backup snapshots (point-in-time recovery).
- **Manual Snapshot**:
  ```bash
  mongodump --uri="$MONGODB_URI" --db=aurafit --out=./backup_$(date +%F)
  ```
- **Restore**:
  ```bash
  mongorestore --uri="$MONGODB_URI" --db=aurafit --drop ./backup_YYYY-MM-DD/aurafit
  ```
