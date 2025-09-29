import os
import pickle
import pathlib
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2.credentials import Credentials

# 📩 The Gmail API scopes we need
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

BASE_DIR = pathlib.Path(__file__).parent.parent.parent
CREDENTIALS_FILE = BASE_DIR / "credentials.json"  # from Google Cloud Console
TOKEN_FILE = BASE_DIR / "token.json"              # generated automatically

def main():
    creds = None

    # 🗝️ Load existing token if available
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    # 🔁 Refresh or create a new one if needed
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("🔄 Refreshing expired credentials...")
            creds.refresh(Request())
        else:
            print("🌐 Launching browser for Google OAuth...")
            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_FILE, SCOPES
            )
            creds = flow.run_local_server(port=0)
        # 💾 Save the new token for future use
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
        print("✅ New token.json created successfully!")

    print("🎉 Gmail API authorization complete. You’re ready to fetch emails!")

if __name__ == "__main__":
    main()
