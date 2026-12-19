const { chromium } = require('playwright');

(async () => {
  // Launch browser with persistent context
  const browser = await chromium.launch({ headless: false });
  const context = await browser.newContext();
  const page = await context.newPage();
  
  // Navigate to sign-in page
  await page.goto('http://127.0.0.1:3002/sign-in');
  
  // Wait for page to load and find email field
  await page.waitForSelector('text="Email address"');
  
  // Find inputs inside the form
  const inputs = await page.$$('form input');
  console.log('Number of inputs:', inputs.length);
  
  // Fill email and password
  if (inputs.length >= 1) {
    await inputs[0].fill('qa-disposable-20261218222551@emberline-qa.test');
    console.log('Filled email');
  }
  if (inputs.length >= 2) {
    await inputs[1].fill('AfzczTDx25QGItE7');
    console.log('Filled password');
  }
  
  // Click sign in button
  await page.click('button:has-text("SIGN IN")');
  
  // Wait for navigation
  await page.waitForLoadState('networkidle');
  
  // Check current URL
  const url = page.url();
  console.log('URL after sign-in:', url);
  
  // Check if we're signed in by trying dashboard
  await page.goto('http://127.0.0.1:3002/dashboard');
  await page.waitForLoadState('networkidle');
  const dashboardUrl = page.url();
  console.log('Dashboard URL:', dashboardUrl);
  
  // Check if dashboard shows user info
  const pageText = await page.textContent('body');
  console.log('Dashboard body length:', pageText ? pageText.length : 0);
  if (pageText) {
    console.log('Dashboard body snippet:', pageText.substring(0, 500));
  }
  
  // Capture screenshots at three resolutions - use page.setViewportSize
  const viewports = [
    { width: 1440, height: 900, name: 'dashboard-1440x900' },
    { width: 768, height: 1024, name: 'dashboard-768x1024' },
    { width: 390, height: 844, name: 'dashboard-390x844' },
  ];
  
  for (const vp of viewports) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.waitForLoadState('networkidle');
    await page.screenshot({ path: `docs/screenshots/phase11-2/${vp.name}.png`, fullPage: true });
    console.log(`Saved dashboard: ${vp.name}`);
  }
  
  // Try workspace
  await page.goto('http://127.0.0.1:3002/workspace');
  await page.waitForLoadState('networkidle');
  const workspaceUrl = page.url();
  console.log('Workspace URL:', workspaceUrl);
  
  const workspaceText = await page.textContent('body');
  console.log('Workspace body length:', workspaceText ? workspaceText.length : 0);
  if (workspaceText) {
    console.log('Workspace body snippet:', workspaceText.substring(0, 500));
  }
  
  for (const vp of viewports) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.waitForLoadState('networkidle');
    await page.screenshot({ path: `docs/screenshots/phase11-2/workspace-${vp.name}.png`, fullPage: true });
    console.log(`Saved workspace: ${vp.name}`);
  }
  
  await browser.close();
})();
