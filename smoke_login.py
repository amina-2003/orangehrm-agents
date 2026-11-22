import os
import sys
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

load_dotenv()

BASE_URL = os.getenv("ORANGEHRM_URL", "http://localhost/orangehrm").rstrip("/")
USER = os.getenv("ORANGEHRM_USER")
PASSWORD = os.getenv("ORANGEHRM_PASSWORD")

if not USER or not PASSWORD:
    sys.exit("ORANGEHRM_USER et ORANGEHRM_PASSWORD doivent être définis dans .env")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    page = browser.new_page()
    try:
        page.goto(f"{BASE_URL}/web/index.php/auth/login")
        page.get_by_placeholder("Username").fill(USER)
        page.get_by_placeholder("Password").fill(PASSWORD)
        page.get_by_role("button", name="Login").click()
        page.wait_for_url("**/dashboard/index", timeout=15000)
        page.get_by_role("link", name="PIM").click()
        page.wait_for_url("**/pim/viewEmployeeList", timeout=15000)
        print("OK :", page.title(), "|", page.url)
    except PWTimeout as e:
        print("ÉCHEC :", e)
        print("URL actuelle :", page.url)
        page.screenshot(path="smoke_error.png")
        sys.exit(1)
    finally:
        browser.close()