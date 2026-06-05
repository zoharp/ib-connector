import { chromium } from 'playwright';

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto('http://localhost:5173', { waitUntil: 'networkidle' });

  // Wait for the options table to load
  await page.waitForSelector('table', { timeout: 5000 }).catch(() => null);
  await new Promise(r => setTimeout(r, 2000));

  // Get all table rows and find Iron Condor
  const rows = await page.locator('tbody tr').all();
  let found = false;

  for (const row of rows) {
    const text = await row.textContent();
    if (text.includes('Iron Condor')) {
      console.log('Iron Condor row found:');
      console.log(text);
      found = true;
      break;
    }
  }

  if (!found) {
    console.log('Iron Condor not found in current view');
  }

  await page.screenshot({ path: 'verify-fix.png' });
  console.log('Screenshot saved to verify-fix.png');
  await browser.close();
})().catch(console.error);
