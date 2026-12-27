"""Click through every group and tab in the running site and fail on any page error.

Usage: python3 tests/smoke_test.py [http://localhost:8099]
Needs: pip install playwright, and a Chromium it can launch.
"""
import sys
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8099"
EXPECTED_GROUPS = ["Playoffs", "This Week", "Standings", "History"]
EXPECTED_TABS = {
    "standings": ["table", "races", "whatif"],
    "week": ["matchups"],
    "playoffs": ["playoffs"],
    "history": ["alltime"],
}


def main():
    failures = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 430, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE)
        page.wait_for_timeout(1500)

        groups = page.eval_on_selector_all("#gnav button", "els => els.map(e => e.textContent.trim())")
        if groups != EXPECTED_GROUPS:
            failures.append(f"groups {groups} != {EXPECTED_GROUPS}")

        opened = page.eval_on_selector_all("main section", "els => els.filter(s => !s.hidden).map(s => s.id)")
        if opened != ["p-playoffs"]:
            failures.append(f"site opens on {opened}, expected the playoffs")

        # Which part of the season leads: the regular season through week 11, the playoffs once week 12 is final.
        for weeks, lead, race in ((11, "Standings", 8), (12, "Playoffs", 8)):
            q = browser.new_page(viewport={"width": 430, "height": 900})
            q.on("pageerror", lambda e: errors.append(str(e)))

            def trimmed(route, request, n=weeks):
                s = route.fetch().json()
                s["weeks"] = {k: v for k, v in s["weeks"].items() if int(k) <= n}
                route.fulfill(json=s)
            q.route("**/api/state", trimmed)
            q.goto(BASE)
            q.wait_for_timeout(1500)
            first = q.eval_on_selector("#gnav button", "e => e.textContent.trim()")
            on = q.eval_on_selector("#gnav [aria-selected=true]", "e => e.textContent.trim()")
            if first != lead or on != lead:
                failures.append(f"after week {weeks}: menu starts with {first}, opens {on}, expected {lead}")
            q.evaluate("document.getElementById('g-standings').click()")
            q.wait_for_timeout(300)
            got = q.eval_on_selector_all("#x-race .po-r", "e => e.length")
            if got != race:
                failures.append(f"after week {weeks}: playoff position lists {got} teams, expected {race}")
            q.close()

        for group, tabs in EXPECTED_TABS.items():
            page.evaluate("g => document.querySelector('#gnav [data-group=\"' + g + '\"]').click()", group)
            page.wait_for_timeout(200)
            shown = page.eval_on_selector_all(
                "#subnav button", "els => els.filter(e => !e.hidden).map(e => e.getAttribute('data-tab'))")
            if shown != tabs:
                failures.append(f"{group} subtabs {shown} != {tabs}")
            for t in tabs:
                page.evaluate("t => document.getElementById('tab-' + t).click()", t)
                page.wait_for_timeout(350)
                visible = page.eval_on_selector_all(
                    "main section", "els => els.filter(s => !s.hidden).map(s => s.id)")
                if visible != ["p-" + t]:
                    failures.append(f"tab {t} shows {visible}")

        # This Week: the Up next preview and Team of the week render with real data.
        page.evaluate("document.getElementById('g-week').click()")
        page.wait_for_timeout(2500)
        nx = page.eval_on_selector_all("#x-next .nx", "els => els.length")
        if nx not in (0, 6):
            failures.append(f"Up next shows {nx} games, expected 6")
        if nx == 0 and not page.eval_on_selector("#x-next", "e => e.textContent.length > 0"):
            failures.append("Up next is empty")
        totw = page.eval_on_selector_all("#x-totw tr", "els => els.length")
        if totw and totw != 9:
            failures.append(f"Team of the week has {totw - 1} players, expected 8")

        # Every table header is sortable.
        bad = page.evaluate("() => [...document.querySelectorAll('main table')].filter(t => t.rows.length && ![...t.rows[0].cells].every(c => c.classList.contains('sortable'))).length")
        if bad:
            failures.append(f"{bad} tables without sortable headers")

        api = page.evaluate("() => fetch('/api/clinch').then(r => r.json())")
        if "teams" not in api:
            failures.append("/api/clinch returned no teams")

        page.evaluate("document.getElementById('g-history').click()")
        page.wait_for_timeout(800)
        page.evaluate("document.getElementById('goduel').click()")
        page.wait_for_timeout(400)
        view = page.evaluate("() => document.querySelector('#x-races .rpills [aria-pressed=\"true\"]') && document.querySelector('#x-races .rpills [aria-pressed=\"true\"]').textContent")
        if view != "Manager duel":
            failures.append(f"All-time duel button opened '{view}'")

        # My season, luck chart and awards render; main navigation fits a phone, with bigger text too.
        page.evaluate("document.getElementById('g-standings').click(); document.getElementById('tab-table').click()")
        page.wait_for_timeout(400)
        page.select_option("#mysel", "3")
        page.wait_for_timeout(1200)
        if page.eval_on_selector_all(".mine .tile", "e => e.length") != 4:
            failures.append("My season card did not render")
        for big in (False, True):
            if big:
                page.evaluate("document.getElementById('big').click()")
                page.wait_for_timeout(200)
            cut = page.evaluate("() => [...document.querySelectorAll('nav button')].filter(e => e.offsetWidth && e.getBoundingClientRect().right > innerWidth).length")
            wide = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
            if cut or wide > 0:
                failures.append(f"phone layout (bigger text {big}): {cut} nav buttons cut off, page {wide}px too wide")
        page.evaluate("document.getElementById('tab-whatif').click()")
        page.wait_for_timeout(400)
        for sel, want in (("#x-luck .lk", 12), ("#x-luck .blr", 12)):
            got = page.eval_on_selector_all(sel, "e => e.length")
            if got != want:
                failures.append(f"{sel}: {got}, expected {want}")
        if not page.eval_on_selector_all("#x-awards .prizeitem", "e => e.length"):
            failures.append("Season awards are empty")

        browser.close()

    if errors:
        failures.append(f"page errors: {errors}")
    if failures:
        print("FAIL")
        for f in failures:
            print(" -", f)
        sys.exit(1)
    print("OK: groups, subtabs, sections, Up next, team of the week, sortable tables, clinch API and duel button all work; no page errors")


if __name__ == "__main__":
    main()
