const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: false });
  const context = await browser.newContext();
  const page = await context.newPage();
  
  // Capture requests
  page.on('request', request => {
    if (request.url().includes('auth/v1/token')) {
      const apiKey = request.headers()['apikey'];
      console.log('API KEY LENGTH:', apiKey ? apiKey.length : 0);
      console.log('API KEY (first 50 chars):', apiKey ? apiKey.substring(0, 50) : 'null');
      
      // Decode the JWT payload
      if (apiKey) {
        try {
          const parts = apiKey.split('.');
          if (parts.length >= 2) {
            const payload = JSON.parse(Buffer.from(parts[1], 'base64').toString());
            console.log('DECODED PAYLOAD:', JSON.stringify(payload));
          }
        } catch (e) {
          console.log('Decode error:', e.message);
        }
      }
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
