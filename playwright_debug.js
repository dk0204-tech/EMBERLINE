const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: false });
  const context = await browser.newContext();
  const page = await context.newPage();
  
  await page.goto('http://127.0.0.1:3002/sign-in');
  await page.waitForSelector('text="Email address"');
  
  const inputs = await page.$$('form input');
  if (inputs.length >= 1) {
    await inputs[0].fill('qa-disposable-20261218222551@emberline-qa.test');
  }
  if (inputs.length >= 2) {
    await inputs[1].fill('AfzczTDx25QGItE7');
  }
  
  // Capture network requests
  const responses = [];
  page.on('response', response => {
    responses.push({ url: response.url(), status: response.status() });
  });
  
  await page.click('button:has-text("SIGN IN")');
  await page.waitForTimeout(3000);
  
  console.log('URL after click:', page.url());
  console.log('Recent responses:');
  responses.slice(-10).forEach(r => console.log(`  ${r.status} ${r.url}`));
  
  // Check if there's a session cookie
  const cookies = await context.cookies();
  console.log('Cookies count:', cookies.length);
  cookies.forEach(c => console.log(`  ${c.name}: ${c.value?.substring(0, 30)}...`));
  
  await browser.close();
})();
