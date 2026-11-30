// Smoke of the whole pilot loop (PLAN W15): signup → verify email → org → admin approves →
// listing → request → accept → transport → ready → picked up → received.
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { expect, test, type Browser, type Page } from '@playwright/test'
import bn from '../src/locales/bn.json' with { type: 'json' }
import { API_LOG } from '../playwright.config.ts'

const run = Date.now().toString(36) // unique names, so reruns on one database don't collide
const PASSWORD = 'e2e-Smoke-Pass-91'
const ADMIN = 'e2eadmin'

// The console email backend logs each mail; take the newest verify link sent to `email`.
async function verifyLink(email: string): Promise<string> {
  let link: string | undefined
  await expect
    .poll(() => {
      const log = readFileSync(API_LOG, 'utf8')
      const at = log.lastIndexOf(`Email to ${email}`)
      link = at < 0 ? undefined : log.slice(at).match(/https?:\/\/\S+\/verify\?token=[\w-]+/)?.[0]
      return link
    })
    .toBeTruthy()
  return new URL(link!).pathname + new URL(link!).search
}

// Dhaka wall-clock time as a datetime-local value, `min` minutes from now.
function local(min: number): string {
  const d = new Date(Date.now() + min * 60_000 + 6 * 3600_000)
  return d.toISOString().slice(0, 16)
}

async function newPage(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext()).newPage()
  page.on('dialog', (d) => void d.accept()) // confirm() before ready / picked up
  return page
}

async function signupWithOrg(browser: Browser, kind: 'restaurant' | 'ngo', name: string) {
  const page = await newPage(browser)
  const user = `${kind}_${run}`
  const email = `${user}@example.com`
  await page.goto('/signup')
  await page.getByLabel(bn.signup.firstName).fill('Test')
  await page.getByLabel(bn.signup.lastName).fill(kind)
  await page.getByLabel(bn.signup.username).fill(user)
  await page.getByLabel(bn.signup.email).fill(email)
  await page.getByLabel(bn.password.label, { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: bn.signup.submit }).click()
  await expect(page).not.toHaveURL(/\/signup/)

  await page.goto(await verifyLink(email))
  await expect(page.getByText(bn.verify.done)).toBeVisible()
  await page.goto('/onboarding')
  await page.getByLabel(bn.orgType[kind]).check()
  await page.getByLabel(bn.org.nameBn).fill(name)
  await page.getByRole('button', { name: bn.org.useMyLocation }).click()
  await page.getByLabel(bn.org.address).fill('বাড়ি ১, রোড ২, ধানমন্ডি')
  await page.getByLabel(bn.org.contactPhone).fill('01711000000')
  await page.getByRole('button', { name: bn.org.submit }).click()
  await expect(page).not.toHaveURL(/\/onboarding/)
  return page
}

test('pilot flow end to end', async ({ browser }) => {
  // First admin comes from the CLI, as in production; it already exists on a rerun.
  try {
    execFileSync(
      'uv',
      ['run', 'python', '-m', 'app.cli', 'create-admin', '--username', ADMIN,
        '--email', 'e2eadmin@example.com', '--first-name', 'E2E', '--last-name', 'Admin'],
      { cwd: '../api', input: `${PASSWORD}\n${PASSWORD}\n`, stdio: 'pipe', env: { ...process.env, ENV: 'test',
        DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'postgresql+asyncpg://localhost/udbritto_e2e' } },
    )
  } catch {
    // username_taken on a rerun
  }

  const restName = `রেস্তোরাঁ ${run}`
  const ngoName = `এনজিও ${run}`
  const rest = await signupWithOrg(browser, 'restaurant', restName)
  const ngo = await signupWithOrg(browser, 'ngo', ngoName)

  const admin = await newPage(browser)
  await admin.goto('/login')
  await admin.getByLabel(bn.login.loginLabel).fill(ADMIN)
  await admin.getByLabel(bn.password.label, { exact: true }).fill(PASSWORD)
  await admin.getByRole('button', { name: bn.login.submit }).click()
  await expect(admin).not.toHaveURL(/\/login/)
  for (const name of [restName, ngoName]) {
    await admin.goto('/admin')
    await admin.getByRole('link', { name }).click()
    await admin.getByRole('button', { name: bn.admin.approve }).click()
    await expect(admin.getByText(bn.orgStatus.approved)).toBeVisible()
  }

  // Restaurant posts a donation.
  const title = `খিচুড়ি ${run}`
  await rest.goto('/listings/new')
  await rest.getByLabel(bn.listing.title).fill(title)
  await rest.getByLabel(bn.listing.quantity).fill('20')
  await rest.getByLabel(bn.listing.donation).check()
  const cooked = rest.getByLabel(bn.listing.cookedAt)
  if (await cooked.isVisible()) await cooked.fill(local(-30))
  await rest.getByLabel(bn.listing.pickupFrom).fill(local(0))
  await rest.getByLabel(bn.listing.deadline).fill(local(90))
  await rest.getByLabel(bn.listing.hygiene).check()
  await rest.getByRole('button', { name: bn.listing.publish }).click()
  await expect(rest).not.toHaveURL(/\/listings\/new/)

  // NGO requests it from Browse.
  await ngo.goto('/browse')
  const card = ngo.locator('article').filter({ hasText: title })
  await card.getByRole('button', { name: bn.order.request }).click()
  await expect(ngo).toHaveURL(/\/orders\/[\w-]+$/)
  const orderUrl = new URL(ngo.url()).pathname

  const status = async (p: Page, s: keyof typeof bn.orderStatus) => {
    await expect(p.getByText(bn.orderStatus[s], { exact: true }).first()).toBeVisible()
  }

  await rest.goto(orderUrl)
  await rest.getByRole('button', { name: bn.order.accept, exact: true }).click()
  await status(rest, 'accepted')
  await rest.getByRole('button', { name: bn.order.propose }).click()

  // The NGO's page polls, so the proposal shows up without a reload (W5); 15 s tick.
  await ngo.getByRole('button', { name: bn.order.agreeTransport }).click({ timeout: 30_000 })
  await status(ngo, 'transport_agreed')

  await rest.reload()
  await rest.getByRole('button', { name: bn.order.markReady }).click()
  await status(rest, 'ready_for_pickup')

  // Handover (R8): the NGO's code, typed in by the restaurant (Bangla digits are fine).
  await ngo.reload()
  const code = await ngo
    .getByText(bn.order.handoverCode, { exact: true })
    .locator('xpath=following-sibling::p[1]')
    .innerText()
  await rest.reload()
  await rest.getByLabel(bn.order.enterCode).fill(code)
  await rest.getByRole('button', { name: bn.order.markPickedUp }).click()
  await status(rest, 'picked_up')

  await ngo.reload()
  await ngo.getByRole('button', { name: bn.order.confirmReceived }).click()
  await status(ngo, 'completed')

  // Rating (T4)
  await ngo.getByRole('radio', { name: bn.rating.starsN.replace('{{n}}', '5') }).check({ force: true })
  await ngo.getByRole('button', { name: bn.rating.submit }).click()
  await expect(ngo.getByText(bn.rating.given.split(':')[0])).toBeVisible()
})
