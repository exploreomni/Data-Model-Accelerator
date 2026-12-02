"""Mandatory Chromium checks, intentionally outside default ``tests`` discovery.

Install .github/requirements/browser.txt and its matching Chromium, then run this
file directly. Missing dependencies, a missing browser and skipped tests fail.
"""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_domain_review_page import files, gold_filter_page, page_module, review, semantic_context


class DomainReviewBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(channel='chromium')
        except BaseException:
            cls.playwright.stop()
            raise
        print('Chromium runtime:', cls.browser.version, flush=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dma-domain-browser-')
        self.addCleanup(self.temp.cleanup)
        self.context = self.browser.new_context(offline=True, service_workers='block')
        self.addCleanup(self.context.close)
        self.tab = self.context.new_page()
        self.errors, self.network = [], []
        self.tab.on('pageerror', lambda error: self.errors.append(str(error)))
        self.tab.on('request', lambda request: self.network.append(request.url)
                    if request.url.startswith(('http:', 'https:')) else None)

    def open_page(self, data=None, embedded_overrides=None):
        data = data or page_module.project(review(), files(), model_context=semantic_context())
        content = page_module.render(data)
        if embedded_overrides:
            # Bypass Python validation deliberately: client escaping must still
            # protect a tampered data block without changing the authorized JS.
            embedded = page_module.page_data(content)
            embedded['dashboards'][0].update(embedded_overrides)
            content = re.sub(r'(?<=id="domain-review-data">).*?(?=</script>)',
                             lambda _: page_module._encode(embedded), content, flags=re.S)
        target = Path(self.temp.name) / 'START_HERE.html'
        target.write_text(content, encoding='utf-8')
        self.tab.goto(target.as_uri())
        expect(self.tab.locator('#v-overview')).to_be_visible()

    def assert_offline_and_clean(self):
        self.assertEqual(self.network, [], 'The offline review attempted a network request')
        self.assertEqual(self.errors, [])

    def test_all_tabs_model_topic_and_code_inspectors_work_offline(self):
        self.open_page()
        for view in page_module.VIEWS:
            self.tab.locator(f'#nav button[data-v="{view}"]').click()
            expect(self.tab.locator(f'#v-{view}')).to_be_visible()
        self.tab.locator('#nav button[data-v="model"]').click()
        self.tab.locator('#abody [data-act="model"]').first.click()
        expect(self.tab.locator('#insp')).to_be_visible()
        expect(self.tab.locator('#insp')).to_contain_text('Grain:')
        self.tab.keyboard.press('Escape')
        expect(self.tab.locator('#insp')).not_to_be_visible()
        self.tab.locator('#spills [data-v="topics"]').click()
        self.tab.locator('#abody [data-act="topic"]').first.click()
        expect(self.tab.locator('#insp')).to_be_visible()
        expect(self.tab.locator('#insp')).to_contain_text('Base view:')
        unbound = self.tab.locator('#insp tr').filter(has_text='unbound_lookup').last
        expect(unbound).to_contain_text('Unverified warehouse binding')
        self.assertEqual(unbound.locator('[data-act="model"]').count(), 0)
        self.tab.locator('#insp [data-act="file"]').first.click()
        expect(self.tab.locator('#v-code')).to_be_visible()
        expect(self.tab.locator('#fview')).to_contain_text('base_view:')
        self.assert_offline_and_clean()

    def test_hostile_text_and_tampered_tile_values_stay_inert(self):
        payload = '<svg data-dma-probe onload="globalThis.__dmaProbe=1"></svg>'
        data = page_module.project(review(), files(), model_context=semantic_context())
        data['meta']['title'] = payload
        for model in data['models']:
            model['desc'] = payload
        data['topics'][0]['label'] = payload
        for row in data['files']:
            row['content'] = '</script>' + payload
        self.open_page(data, {'n_query_tiles': 1, 'n_served': payload,
                              'n_partly_served': payload, 'n_not_served': payload})
        expect(self.tab.locator('#v-overview h1')).to_contain_text(payload)
        expect(self.tab.locator('#v-overview')).to_contain_text(payload + ' served')
        self.tab.locator('#nav button[data-v="model"]').click()
        self.tab.locator('#abody [data-act="model"]').first.click()
        expect(self.tab.locator('#insp')).to_contain_text(payload)
        self.tab.locator('#insp [data-act="file"]').first.click()
        expect(self.tab.locator('#fview')).to_contain_text('</script>' + payload)
        self.tab.locator('#nav button[data-v="model"]').click()
        self.tab.locator('#spills [data-v="topics"]').click()
        self.tab.locator('#abody [data-act="topic"]').first.click()
        expect(self.tab.locator('#insp h2')).to_have_text(payload)
        self.assertEqual(self.tab.locator('[data-dma-probe]').count(), 0)
        self.assertTrue(self.tab.evaluate('globalThis.__dmaProbe === undefined'))
        self.assert_offline_and_clean()

    def test_gold_filter_exact_names_quotes_and_keyboard_selection(self):
        self.open_page(gold_filter_page())
        self.tab.locator('#nav button[data-v="model"]').click()
        field = self.tab.get_by_role('combobox')
        gold = 'wh_orders__orders_fct'
        field.fill(gold.upper())
        expect(self.tab.locator('#glist [role="option"]')).to_have_text([gold + '_daily', gold])
        expect(self.tab.locator('#glist .act')).to_have_text(gold)
        field.press('Enter')
        expect(field).to_have_value(gold)
        expect(self.tab.locator('#abody .fnote code')).to_have_text(gold)
        for arrow in ('ArrowUp', 'ArrowDown'):
            field.fill(gold)
            field.press(arrow)
            expect(self.tab.locator('#glist .act')).to_have_text(gold + '_daily')
            field.press('Enter')
            expect(field).to_have_value(gold + '_daily')
            expect(self.tab.locator('#abody .fnote code')).to_have_text(gold + '_daily')
        for value in (f'"analytics"."gold"."{gold}"', f'[analytics].[gold].[{gold}]',
                      f'`analytics`.`gold`.`{gold}`', f'`analytics.gold.{gold.upper()}`'):
            self.tab.get_by_role('button', name='Clear filter', exact=True).click()
            field.fill(value)
            expect(field).to_have_value(gold)
            expect(self.tab.locator('#glist')).not_to_be_visible()
            expect(self.tab.locator('#abody .fnote code')).to_have_text(gold)
        self.tab.get_by_role('button', name='Clear filter', exact=True).click()
        expect(field).to_have_value('')
        expect(self.tab.locator('#abody .fnote')).to_have_count(0)
        self.assert_offline_and_clean()

    def test_pipeline_lineage_zoom_and_details(self):
        self.open_page(gold_filter_page())
        self.tab.set_viewport_size({'width': 900, 'height': 700})
        self.tab.locator('#nav button[data-v="model"]').click()
        self.tab.locator('#apills [data-a="orders"]').click()
        frame, svg = self.tab.locator('#pframe'), self.tab.locator('#psvg')
        node = svg.locator('.pn[data-id="int_orders__orders"]')
        node.hover()
        expect(svg).to_have_class(re.compile(r'\bhl\b'))
        expect(svg.locator('.pe.on')).not_to_have_count(0)
        self.tab.mouse.move(1, 1)
        self.tab.evaluate("Z.full = 0.5; sizeTo(0.5)")
        node.click()
        expect(self.tab.locator('#lbar')).to_contain_text('Lineage of int_orders__orders')
        expect(self.tab.get_by_role('combobox')).to_have_value('int_orders__orders')
        expect(self.tab.locator('#pzl')).to_have_text('100%')
        expect(self.tab.locator('#insp')).not_to_be_visible()
        svg.get_by_role('button', name='Filter to the lineage of stg_shop__orders').press('Enter')
        expect(self.tab.locator('#lbar')).to_contain_text('Lineage of stg_shop__orders')
        self.tab.get_by_role('button', name='← Back').click()
        expect(self.tab.locator('#lbar')).to_contain_text('Lineage of int_orders__orders')
        expect(self.tab.get_by_role('button', name='← Back')).to_have_count(0)
        self.tab.get_by_role('button', name='× Close lineage view').click()
        expect(self.tab.locator('#lbar')).to_have_count(0)
        expect(self.tab.locator('#pzl')).to_have_text('50%')
        expect(self.tab.get_by_role('combobox')).to_have_value('')
        box = frame.bounding_box()
        self.tab.mouse.move(box['x'] + 40, box['y'] + 20)
        self.tab.keyboard.down('Control')
        self.tab.mouse.wheel(0, -100)
        self.tab.keyboard.up('Control')
        expect(self.tab.locator('#pzl')).to_have_text('60%')
        self.assertEqual(self.tab.evaluate('window.visualViewport.scale'), 1)
        self.tab.get_by_role('button', name='Fit').click()
        expect(self.tab.locator('#pjump')).to_be_hidden()
        self.tab.get_by_role('button', name='100%', exact=True).click()
        expect(self.tab.locator('#pjump')).to_be_visible()
        svg.get_by_role('button', name='Details of int_orders__orders').press('Space')
        expect(self.tab.locator('#insp h2')).to_have_text('int_orders__orders')
        expect(self.tab.locator('#lbar')).to_have_count(0)
        self.assert_offline_and_clean()

    def test_csp_blocks_injected_inline_handlers_and_scripts(self):
        self.tab.add_init_script("""globalThis.__dmaViolations = [];
            document.addEventListener('securitypolicyviolation', event =>
                globalThis.__dmaViolations.push(event.effectiveDirective));""")
        self.open_page()
        self.tab.evaluate("""() => {
            const button = document.createElement('button');
            button.id = 'inline-handler-probe';
            button.textContent = 'CSP probe';
            button.setAttribute('onclick', 'globalThis.__dmaHandlerRan = true');
            document.body.appendChild(button);
            const script = document.createElement('script');
            script.textContent = 'globalThis.__dmaScriptRan = true';
            document.body.appendChild(script);
        }""")
        self.tab.locator('#inline-handler-probe').click()
        self.tab.wait_for_function("globalThis.__dmaViolations.includes('script-src-attr') && "
                                   "globalThis.__dmaViolations.includes('script-src-elem')")
        self.assertTrue(self.tab.evaluate('globalThis.__dmaHandlerRan === undefined && '
                                         'globalThis.__dmaScriptRan === undefined'))
        self.assert_offline_and_clean()


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DomainReviewBrowserTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() and result.testsRun == 5 and not result.skipped else 1)
