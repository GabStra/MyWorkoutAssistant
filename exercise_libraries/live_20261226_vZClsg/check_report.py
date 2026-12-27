from pathlib import Path
import json
from playwright.sync_api import sync_playwright
here=Path(__file__).parent.resolve()
data=json.loads((here/'comparison.json').read_text())
with sync_playwright() as ctx:
    b=ctx.chromium.launch()
    page=b.new_page()
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto((here/'comparison.html').as_uri())
    assert page.locator('#body tr').count()==sum(map(len,data.values()))
    for label,key in [('Added','added'),('Missing','missing'),('Matched','retained')]:
        page.locator(f'button[value="{label}"]').click()
        assert page.locator('#body tr').count()==len(data[key])
    page.select_option('select#equipment',label='Barbell')
    page.fill('#query','deadlift')
    assert page.locator('#body tr').count()>0
    page.locator('#body summary').first.click()
    assert page.locator('details[open]').count()==1
    page.set_viewport_size(dict(width=375,height=800))
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert not errors,errors
    print('Report counts, filters, details and mobile width passed.')
    b.close()
