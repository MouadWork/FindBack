"""Builders shared by several test modules."""

from findback_backend.settings import TEST_PROJECT_ID, Environment, Settings

PROJECT_BY_ENV = {
    Environment.DEV: "demo-findback-dev",
    Environment.TEST: TEST_PROJECT_ID,
    Environment.PREVIEW: "findback-campus-prod",
    Environment.PROD: "findback-campus-prod",
}


def settings_for(env: Environment) -> Settings:
    """Valid settings for ``env``. Dev/test callers must also use the emulator_env fixture."""
    if env is Environment.PROD:
        return Settings.model_validate(
            {
                "env": "prod",
                "firebase_project_id": PROJECT_BY_ENV[env],
                "frontend_origin": "https://findback.example.edu",
                "backend_public_url": "https://api.findback.example.edu",
                "firebase_web_api_key": "web-api-key-value",
                "token_signing_key": "test-signing-key-0123456789abcdefghij",
                "google_oauth_client_id": "client-id.apps.googleusercontent.com",
                "google_oauth_client_secret": "client-secret-value",
            }
        )
    if env is Environment.PREVIEW:
        return Settings.model_validate(
            {
                "env": "preview",
                "firebase_project_id": PROJECT_BY_ENV[env],
                "firebase_web_api_key": "web-api-key-value",
            }
        )
    return Settings.model_validate(
        {
            "env": env.value,
            "firebase_project_id": PROJECT_BY_ENV[env],
            "firestore_emulator_host": "127.0.0.1:8080",
            "firebase_auth_emulator_host": "127.0.0.1:9099",
        }
    )
