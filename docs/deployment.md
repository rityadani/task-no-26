# Deployment Guide

## Prerequisites

- Python 3.11
- Node.js 20+
- Access to the project workspace and local environment configuration

## Backend runtime

1. Open the backend directory.
2. Install project dependencies from the backend requirements file.
3. Configure environment variables using the example file if needed.
4. Start the service with the packaged entrypoint.

Example:

```bash
cd backend
python -m pip install -r requirements.txt
python run.py --host 0.0.0.0 --port 8000
```

## Frontend runtime

1. Open the frontend directory.
2. Install dependencies with npm.
3. Run the Vite development server or build for production.

Example:

```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0
```

For a production bundle:

```bash
cd frontend
npm run build
```

## Environment expectations

- `TANTRA_ENV` should be set to the target environment, such as `staging` or `production`
- Secrets and internal signing values must be managed outside source control
- The service expects service-level auth secrets and authority-boundary settings to match the deployment platform configuration

## Production notes

- Back the SQLite database and rule-pack export files with persistent storage in a managed environment
- Run the service behind a controlled ingress or internal gateway
- Use reverse proxy, TLS termination, and secret-store integration for production readiness
- Monitor Prometheus metrics plus distributed tracing before broad rollout
