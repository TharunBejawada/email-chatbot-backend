import json
import os
import re

WHITELIST_FILE = os.path.join(os.path.dirname(__file__), "../../whitelist.json")

def load_whitelist():
    with open(WHITELIST_FILE, "r") as f:
        return json.load(f)

def extract_email(sender: str) -> str:
    """Extracts the email address from 'Name <email@domain.com>' format."""
    match = re.search(r'[\w\.-]+@[\w\.-]+', sender)
    return match.group(0) if match else sender

def is_whitelisted(sender: str) -> bool:
    whitelist = load_whitelist()
    vendors = whitelist.get("vendors", [])
    domains = whitelist.get("domains", [])

    email = extract_email(sender)

    # Check exact match
    if email in vendors:
        return True

    # Check domain match
    for domain in domains:
        if email.endswith("@" + domain):
            return True

    return False
