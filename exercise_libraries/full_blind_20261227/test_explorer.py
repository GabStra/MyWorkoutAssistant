"""Smoke-test the local explorer without accessing any remote site."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
base=Path(__file__).parent.resolve()
read=lambda f:json.loads((base/f).read_text())
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/google-chrome',headless=True)
    page=browser.new_page()
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto((base/'audit.html').as_uri())
    n=read('summary.json')['fresh']
    assert page.locator('details').count()==n['total']
    page.select_option('#verdict','issue')
    assert page.locator('details').count()==n['verdicts'].get('issue',0)
    page.select_option('#verdict','')
    page.select_option('#change','Absent')
    assert page.locator('details').count()==len(read('reconciled-overlap.json')['absent'])
    page.select_option('#change','Added')
    assert page.locator('details').count()==len(read('reconciled-overlap.json')['added'])
    page.select_option('#change','')
    page.locator('summary').first.click()
    assert page.locator('details[open] p').first.is_visible()
    page.fill('#search','no-exercise-should-match')
    assert not page.locator('details').count()
    page.set_viewport_size(dict(width=390,height=844))
    page.fill('#search','')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors,errors
    browser.close()
    print('Explorer counts, filtering, expansion and mobile width verified.')
