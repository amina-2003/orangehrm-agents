from playwright.sync_api import sync_playwright

BASE_URL = "http://localhost/orangehrm"   # à adapter

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    page = browser.new_page()
    page.goto(f"{BASE_URL}/web/index.php/auth/login")
    page.get_by_placeholder("Username").fill("Admin")
    page.get_by_placeholder("Password").fill("admin123")
    page.get_by_role("button", name="Login").click()
    page.get_by_role("link", name="PIM").click()
    page.wait_for_url("**/pim/viewEmployeeList")
    print("OK :", page.title())
    browser.close()