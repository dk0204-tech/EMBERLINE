const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: false });
  const context = await browser.newContext();
  const page = await context.newPage();
  
  // Capture requests
  const requests = [];
  page.on('request', request => {
    if (request.url().includes('auth/v1/token')) {
      console.log('REQUEST URL:', request.url());
      console.log('REQUEST METHOD:', request.method());
      console.log('REQUEST HEADERS:', JSON.stringify(request.headers(), null, 2));
      console.log('REQUEST POST DATA:', request.postData());
    }
  });
  
  page.on('response', response => {
    if (response.url().includes('auth/v1/token')) {
      console.log('RESPONSE STATUS:', response.status());
      response.text().then(t => console.log('RESPONSE BODY:', t.substring(0, 200)));
    }
  });
  
  await page.goto('http://127.0.0.1:3002/sign-in');
  await page.waitForSelector('text="Email address"');
  
  const inputs = await page.$$('form input');
  if (inputs.length >= 1) {
    await inputs[0].fill('qa-disposable-20261218222551@emberline-qa.test');
  }
  if (inputs.length >= 2) {
    await inputs[1].fill('AfzczTDx25QGItE7');
  }
  
  await page.click('button:has-text("SIGN IN")');
  await page.waitForTimeout(3000);
  
  await browser.close();
})();
