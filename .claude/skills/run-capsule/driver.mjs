#!/usr/bin/env node
// Drives Capsule end to end: builds the CSS, writes a fixture library, starts
// Flask on its own port with temp data, and runs a headless browser flow
// against it. Never touches the real data/ directory.
//
// Sessions in different checkouts don't share anything: each keeps its files in
// .run/ beside this script, and each server gets its own free port.
//
//   node .claude/skills/run-capsule/driver.mjs run     # up + smoke + down
//   node .claude/skills/run-capsule/driver.mjs up      # start server, leave running
//   node .claude/skills/run-capsule/driver.mjs smoke   # run the flow against a running server
//   node .claude/skills/run-capsule/driver.mjs down    # stop the server
//
// Env (all optional): CAPSULE_PORT (default: any free port), CAPSULE_CHROME (browser path;
// defaults to /usr/local/bin/chromium when present, else Playwright's own build).

import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, openSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { connect, createServer } from 'node:net';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, '..', '..', '..');
const runDir = join(here, '.run');
const paths = {
  db: join(runDir, 'metadata.db'),
  state: join(runDir, 'state.json'),
  digests: join(runDir, 'digests.json'),
  push: join(runDir, 'push.json'),
  logins: join(runDir, 'login_failures.json'),
  freeform: join(runDir, 'freeform.db'),
  context: join(runDir, 'context.db'),
  related: join(runDir, 'related.db'),
  settings: join(runDir, 'settings.json'),
  log: join(runDir, 'server.log'),
  pid: join(runDir, 'server.pid'),
  port: join(runDir, 'server.port'),
  shots: join(runDir, 'shots'),
};
const baseFor = (port) => `http://127.0.0.1:${port}`;
let base; // the running server's address, set by up() and smoke()
// Throwaway login for the test server only. Never the real AUTH_PASSWORD.
const authUser = 'capsule';
const authPassword = 'run-capsule';
const python = join(repo, 'venv', 'bin', 'python');
const chromeExe =
  process.env.CAPSULE_CHROME ||
  (existsSync('/usr/local/bin/chromium') ? '/usr/local/bin/chromium' : undefined);

function serverPid() {
  if (!existsSync(paths.pid)) return null;
  const pid = Number(readFileSync(paths.pid, 'utf8'));
  try {
    process.kill(pid, 0);
    return pid;
  } catch {
    rmSync(paths.pid, { force: true });
    return null;
  }
}

// Returns `wanted` if nothing is listening there, or any free port when it is 0.
function freePort(wanted) {
  return new Promise((done, fail) => {
    const probe = createServer();
    probe.once('error', () => fail(new Error(`port ${wanted} is in use; unset CAPSULE_PORT to pick a free one`)));
    probe.listen(wanted, '127.0.0.1', () => {
      const { port } = probe.address();
      probe.close(() => done(port));
    });
  });
}

async function waitForServer(timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(base + '/');
      if (res.status < 500) return;
    } catch {
      // not listening yet
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  const tail = existsSync(paths.log) ? readFileSync(paths.log, 'utf8').slice(-1500) : '';
  throw new Error(`server did not answer on ${base} within ${timeoutMs / 1000}s\n--- server.log tail ---\n${tail}`);
}

async function up() {
  if (serverPid()) throw new Error(`already running (pid ${serverPid()}); run "down" first`);
  if (!existsSync(python)) {
    throw new Error('venv missing. Create it: python3 -m venv venv && venv/bin/pip install -r requirements.txt');
  }
  const tailwind = join(repo, 'node_modules', '.bin', 'tailwindcss');
  if (!existsSync(tailwind)) throw new Error('node_modules missing. Run: npm install (repo root)');

  // Checked first: a server already on the port would answer in place of ours.
  const port = await freePort(Number(process.env.CAPSULE_PORT || 0));
  base = baseFor(port);

  mkdirSync(paths.shots, { recursive: true });
  rmSync(paths.db, { force: true });
  rmSync(paths.state, { force: true });
  rmSync(paths.digests, { force: true });
  rmSync(paths.push, { force: true });
  // The smoke run is refused once on purpose, and those add up to a lockout.
  rmSync(paths.logins, { force: true });
  rmSync(paths.freeform, { force: true });
  rmSync(paths.settings, { force: true });
  rmSync(paths.context, { force: true });
  rmSync(paths.related, { force: true });

  execFileSync(tailwind, ['-i', 'app/static/css/input.css', '-o', 'app/static/css/output.css', '--minify'], {
    cwd: repo,
    stdio: 'inherit',
  });
  execFileSync(python, [join(here, 'make_fixture.py'), paths.db, paths.context], { cwd: repo, stdio: 'inherit' });

  const log = openSync(paths.log, 'w');
  const child = spawn(python, ['-m', 'flask', 'run', '--host', '127.0.0.1', '--port', String(port)], {
    cwd: repo,
    detached: true,
    stdio: ['ignore', log, log],
    env: {
      ...process.env,
      FLASK_APP: 'app',
      BOOKS_DB_PATH: paths.db,
      HIGHLIGHTS_STATE_FILE: paths.state,
      DIGEST_FILE: paths.digests,
      PUSH_FILE: paths.push,
      LOGIN_FAILURES_FILE: paths.logins,
      FREEFORM_DB: paths.freeform,
      CONTEXT_DB: paths.context,
      SETTINGS_FILE: paths.settings,
      RELATED_DB: paths.related,
      SECRET_KEY: 'run-capsule',
      AUTH_USERNAME: authUser,
      AUTH_PASSWORD: authPassword,
    },
  });
  child.unref();
  writeFileSync(paths.pid, String(child.pid));
  writeFileSync(paths.port, String(port));
  try {
    await waitForServer();
  } catch (err) {
    down();
    throw err;
  }
  console.log(`up: Capsule on ${base} (pid ${child.pid}, log ${paths.log})`);
}

function down() {
  const pid = serverPid();
  if (!pid) {
    console.log('down: nothing running');
    return;
  }
  // The server was spawned detached, so its pid is also its process group id.
  process.kill(-pid, 'SIGTERM');
  rmSync(paths.pid, { force: true });
  console.log(`down: stopped pid ${pid}`);
}

// A stand-in for the network between the phone and the server: stop() cuts it off for
// everything, the service worker included (Playwright's setOffline leaves workers online).
async function startNetwork(port) {
  const sockets = new Set();
  const server = createServer((client) => {
    const upstream = connect(port, '127.0.0.1');
    for (const socket of [client, upstream]) {
      sockets.add(socket);
      socket.on('close', () => sockets.delete(socket));
      socket.on('error', () => socket.destroy());
    }
    client.pipe(upstream).pipe(client);
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return {
    url: baseFor(server.address().port),
    stop: () => new Promise((done) => {
      server.close(() => done());
      sockets.forEach((socket) => socket.destroy());
    }),
  };
}

function readState() {
  return existsSync(paths.state) ? JSON.parse(readFileSync(paths.state, 'utf8')) : {};
}

async function smoke() {
  if (!serverPid()) throw new Error('server is not running; run "up" first');
  base = baseFor(readFileSync(paths.port, 'utf8'));

  const check = (cond, label) => {
    if (!cond) throw new Error(`FAILED: ${label}`);
    console.log(`ok - ${label}`);
  };

  const browser = await chromium.launch({
    executablePath: chromeExe,
    headless: true,
    args: ['--no-sandbox'],
  });
  const problems = [];
  let network; // closed in "finally": left open, it keeps a failed run from exiting
  try {
    const context = await browser.newContext({
      viewport: { width: 430, height: 900 },
      // Sent on every request: a browser without it is redirected to the login form, not challenged.
      extraHTTPHeaders: { Authorization: `Basic ${Buffer.from(`${authUser}:${authPassword}`).toString('base64')}` },
    });
    const page = await context.newPage();

    // 0. Without credentials the server must refuse the page.
    const anon = await fetch(base + '/');
    check(anon.status === 401, 'anonymous request is refused with 401');
    page.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
    page.on('console', (m) => {
      if (m.type() === 'error' && !m.text().includes('Failed to load resource')) {
        problems.push(`console error: ${m.text()}`);
      }
    });
    page.on('response', (r) => {
      if (r.status() >= 500) problems.push(`HTTP ${r.status()} ${r.url()}`);
    });
    const shot = (name) => page.screenshot({ path: join(paths.shots, name), fullPage: true });
    // Opens a card's "⋯" menu and picks from it.
    const chooseFromMenu = async (card, selector) => {
      await card.locator('summary[aria-label="More actions"]').click();
      await card.locator(selector).click();
    };

    // 1. Front page: three random highlights.
    await page.goto(base + '/');
    await page.waitForSelector('.highlight');
    check((await page.locator('.highlight').count()) === 3, 'front page shows 3 random highlights');
    await shot('01-random.png');

    // 2. Books page renders its sections.
    await page.goto(base + '/books');
    check((await page.locator('#books-list li').count()) > 0, 'books page renders');
    await shot('02-books.png');

    // 3. Favorite a highlight on a book page; the state must land in HIGHLIGHTS_STATE_FILE.
    await page.goto(base + '/book/2');
    const noteCard = page.locator('.highlight', { hasText: 'Highlight with a note' });
    const noteId = await noteCard.locator('.favorite-btn').getAttribute('data-annotation-id');
    // A tap is enough, with no question first, and tapping again takes it back.
    const prompts = [];
    const refuse = async (d) => {
      prompts.push(d.message());
      await d.dismiss();
    };
    page.on('dialog', refuse);
    const favoriteIs = (value) =>
      page.waitForSelector(`.highlight:has-text("Highlight with a note") .favorite-btn[data-is-favorite="${value}"][aria-pressed="${value}"]`);
    await noteCard.locator('.favorite-btn').click();
    check(prompts.length === 0, 'favoriting asks no question');
    await favoriteIs(true);
    await noteCard.locator('.favorite-btn').click();
    await favoriteIs(false);
    check(readState()[noteId]?.favorite === false, 'tapping the star again unfavorites');
    await noteCard.locator('.favorite-btn').click();
    await favoriteIs(true);
    page.off('dialog', refuse);
    check(readState()[noteId]?.favorite === true, `favorite written to state file (annotation ${noteId})`);

    // 4. Mark the same highlight as read.
    await noteCard.locator('.last-read-btn').click();
    await noteCard.locator('.last-read').filter({ hasNotText: 'mark as read' }).waitFor();
    check(Boolean(readState()[noteId]?.last_read), 'read timestamp written to state file');
    await page.screenshot({ path: join(paths.shots, '03-book.png'), fullPage: true });

    // 4b. A mark can be undone for a few seconds, then the offer goes away.
    const otherCard = page.locator('.highlight', { hasText: 'Favorited highlight' });
    const otherRead = otherCard.locator('.last-read-btn');
    const otherId = await otherRead.getAttribute('data-annotation-id');
    await otherRead.click();
    await otherCard.locator('.undo-read-btn').waitFor();
    check(await otherRead.isDisabled(), 'a second tap cannot count as a second read');
    await shot('15-undo.png');
    await otherCard.locator('.undo-read-btn').click();
    await otherCard.locator('.last-read', { hasText: 'mark as read' }).waitFor();
    check(!readState()[otherId].last_read, 'undo takes the mark back');
    check((await otherRead.isEnabled()) && (await otherCard.locator('.undo-read-btn').count()) === 0, 'the button works again after undo');
    await otherRead.click();
    await otherCard.locator('.undo-read-btn').waitFor();
    await otherCard.locator('.undo-read-btn').waitFor({ state: 'detached', timeout: 15000 });
    check((await otherRead.isEnabled()) && Boolean(readState()[otherId].last_read), 'the offer to undo expires and the mark stays');

    // 5. Front page with favorites + read filters: exactly the one highlight that passes both.
    await page.goto(base + '/');
    await page.click('#filter-menu-button');
    await page.check('input[name="fav"][value="yes"]');
    await page.check('input[name="read"][value="read"]');
    await page.click('#apply-filters');
    await page.waitForFunction(() => document.querySelectorAll('.highlight').length === 1);
    check(
      (await page.locator('.highlight', { hasText: 'Highlight with a note' }).count()) === 1,
      'front page under filters returns the one favorite that is also read',
    );
    check(
      (await page.locator('#filter-notice').innerText()).includes('read only · favorites only'),
      'front page says which filters are on',
    );
    await shot('04-filtered-random.png');

    // 6. The filters stay on the page they were set on.
    await page.goto(base + '/book/2');
    check(
      (await page.locator('.highlight').count()) === 2 && (await page.locator('#filter-notice').count()) === 0,
      'another page is not filtered',
    );
    await page.goto(base + '/?fav=yes&read=read');
    await page.click('#clear-filters');
    await page.waitForFunction(() => document.querySelectorAll('.highlight').length === 3);
    check((await page.locator('#filter-notice').count()) === 0, '"clear" turns the filters off');

    // 7. The star in the bar narrows flashback and review, and leaves other pages alone.
    const star = page.locator('#favorites-only');
    await page.goto(base + '/due');
    const allDue = await page.locator('.highlight').count();
    await star.click();
    await page.locator('#favorites-only[aria-pressed="true"]').waitFor();
    const favoriteIds = Object.entries(readState()).filter(([, entry]) => entry.favorite).map(([id]) => id);
    const dueIds = await page.locator('.highlight .favorite-btn').evaluateAll((buttons) => buttons.map((b) => b.dataset.annotationId));
    check(dueIds.length < allDue && dueIds.every((id) => favoriteIds.includes(id)), 'the due page lists only favorites');
    check((await page.locator('#favorites-notice').count()) === 1, 'the due page says it is narrowed');
    await shot('04b-favorites-due.png');
    await page.goto(base + '/book/2');
    check(
      (await page.locator('.highlight').count()) < 2 && (await page.locator('#favorites-notice').count()) === 1,
      'a book page is narrowed and says so',
    );
    await page.goto(base + '/search');
    check((await page.locator('#favorites-notice').count()) === 1, 'search says it is narrowed');
    await shot('05b-favorites-search.png');
    await page.goto(base + '/focused?book_id=2');
    check((await page.locator('#favorites-only[aria-pressed="false"]').count()) === 1, 'entering focused view turns the star off');
    await star.click();
    await page.locator('#favorites-only[aria-pressed="true"]').waitFor();
    check((await page.locator('#favorites-notice').count()) === 1, 'turned on in focused view, it says so there');
    await page.locator('#next-link').click();
    check((await page.locator('#favorites-only[aria-pressed="true"]').count()) === 1, 'it stays on while stepping');
    await shot('05c-favorites-focused.png');
    await page.goto(base + '/books');
    check(
      (await page.locator('#favorites-notice').innerText()).includes('flashback showing only favorites'),
      'the books page says which sections are narrowed',
    );
    await shot('05-favorites-books.png');
    await page.click('#favorites-off');
    await page.locator('#favorites-only[aria-pressed="false"]').waitFor();
    check((await page.locator('#favorites-notice').count()) === 0, '"show all" turns it off');

    // 9. Digest page offers push notifications, and the service worker installs from the root.
    await page.goto(base + '/digest/today');
    await page.locator('#push-enable').waitFor();
    const scope = await page.evaluate(async () => {
      await navigator.serviceWorker.register('/sw.js');
      return (await navigator.serviceWorker.ready).scope;
    });
    check(scope === base + '/', 'digest page offers notifications and the service worker is active');
    await shot('07-digest.png');

    // 9b. Day links: store a past day, step back to it from today, then return.
    const digests = JSON.parse(readFileSync(paths.digests, 'utf8'));
    const [todayIds] = Object.values(digests);
    writeFileSync(paths.digests, JSON.stringify({ ...digests, '2026-01-02': todayIds }));
    await page.reload();
    await page.click('a[rel="prev"]');
    await page.waitForURL(/\/digest\/2026-01-02/);
    check((await page.locator('a[rel="prev"]').count()) === 0, 'oldest digest has no previous link');
    await shot('07b-past-digest.png');
    await page.click('a[rel="next"]');
    await page.waitForURL(/\/digest\/today/);
    check((await page.locator('a[rel="next"]').count()) === 0, "day links go back and forth; today has no next link");

    // 10. Archive a highlight: it leaves the book page, shows on the archived page, and can be restored.
    await page.goto(base + '/book/2');
    await chooseFromMenu(noteCard, '.archive-btn');
    await page.waitForSelector('.highlight.opacity-50 .archive-btn[data-is-archived="true"]', { state: 'attached' });
    await page.goto(base + '/book/2');
    check((await page.locator('.highlight').count()) === 1, 'archived highlight is gone from its book page');
    await page.goto(base + '/archived');
    check((await page.locator('.highlight').count()) === 1, 'archived page lists the archived highlight');
    await shot('08-archived.png');
    await page.locator('.highlight a[href^="/focus/"]').click();
    await page.waitForURL(/focused.*archived=1|archived=1.*focused/);
    check((await page.getByText('1 / 1', { exact: true }).count()) > 0, 'archived timestamp opens focused view');
    await page.goto(base + '/archived');
    await chooseFromMenu(page.locator('.highlight'), '.archive-btn');
    await page.waitForSelector('.highlight.opacity-50 .archive-btn[data-is-archived="false"]', { state: 'attached' });
    await page.goto(base + '/book/2');
    check((await page.locator('.highlight').count()) === 2, 'unarchiving restores the highlight');

    // 11. Focused view: after archiving, "next" still leads to the following highlight.
    await page.goto(base + '/focused?book_id=1&index=0');
    const following = await page.locator('#next-link').getAttribute('href');
    await chooseFromMenu(page.locator('.highlight'), '.archive-btn');
    await page.waitForSelector('.archive-btn[data-is-archived="true"]', { state: 'attached' });
    await page.click('#next-link');
    await page.waitForURL(base + following);
    check((await page.getByText('1 / 2', { exact: true }).count()) > 0, 'next after archiving skips nothing');

    // 12. Add freeform highlights, then find them under Books and Other items.
    for (const [kind, title] of [['book', 'A Paper Book'], ['other', 'Recipes']]) {
      await page.goto(base + '/freeform');
      await page.selectOption('#freeform-kind', kind);
      await page.fill('#freeform-title', title);
      await page.fill('#freeform-text', `Typed into the form for ${title}`);
      await page.click('form button[type="submit"]');
      await page.locator('.highlight', { hasText: `Typed into the form for ${title}` }).waitFor();
    }
    await shot('09-freeform.png');
    await page.goto(base + '/books');
    check((await page.locator('#books-list', { hasText: 'A Paper Book' }).count()) === 1, 'freeform book is listed under Books');
    await page.click('#list >> text=Other items');
    await page.waitForURL(/show=other/);
    check((await page.locator('#books-list li').count()) === 1, 'Other items lists only the other collection');
    await shot('10-other-items.png');

    // 12b. A deleted freeform highlight goes to the trash, from where it can be restored or
    // deleted for good. Saying no to the question keeps it in the trash.
    await page.goto(base + '/freeform');
    await page.selectOption('#freeform-kind', 'other');
    await page.fill('#freeform-title', 'Scratch');
    await page.fill('#freeform-text', 'Typed by mistake');
    await page.click('form button[type="submit"]');
    const mistake = page.locator('.highlight', { hasText: 'Typed by mistake' });
    const trashIt = async () => {
      await chooseFromMenu(mistake, 'a:has-text("edit highlight")');
      page.once('dialog', (d) => d.accept());
      await page.click('text=Move to trash');
      await page.waitForURL(/\/freeform$/);
    };
    await trashIt();
    check((await mistake.count()) === 0, 'deleting takes it off the page');
    await page.click('#more-menu summary');
    await page.click('#more-menu >> text=trash');
    await page.waitForURL(/\/trash$/);
    const old = page.locator('button:has-text("delete items trashed over 30 days ago")');
    check(await old.isDisabled(), 'nothing is old enough to sweep');
    await page.click('button:has-text("restore")');
    await page.waitForURL(/\/trash$/);
    await page.goto(base + '/freeform');
    check((await mistake.count()) === 1, 'restore brings it back');
    await trashIt();
    await page.goto(base + '/trash');
    await shot('19-trash.png');
    const asked = page.waitForEvent('dialog').then(async (d) => {
      await d.dismiss();
      return d.message();
    });
    await page.click('button:has-text("delete permanently")');
    check((await asked).includes('cannot be undone'), 'deleting for good asks first');
    await page.reload();
    check((await page.getByText('Typed by mistake').count()) === 1, 'saying no keeps it in the trash');
    page.once('dialog', (d) => d.accept());
    await page.click('button:has-text("delete permanently")');
    await page.getByText('The trash is empty.').waitFor();

    // 12b2. A Calibre highlight is trashed from its card, after a question, and restored.
    {
      await page.goto(base + '/book/2');
      const card = page.locator('.highlight').first();
      const before = await page.locator('.highlight').count();
      const passage2 = (await card.locator('[data-highlight-text]').innerText()).trim();
      page.once('dialog', (d) => d.dismiss());
      await chooseFromMenu(card, 'button:has-text("delete")');
      check((await card.locator('[data-highlight-text]').count()) === 1, 'saying no keeps the card');
      const question = page.waitForEvent('dialog').then(async (d) => {
        await d.accept();
        return d.message();
      });
      await chooseFromMenu(card, 'button:has-text("delete")');
      check((await question).includes('to the trash?'), 'trashing from a card asks first');
      await card.getByText('Moved to the trash.').waitFor();
      await shot('19b-trashed-card.png');
      await page.reload();
      check((await page.locator('.highlight').count()) === before - 1, 'the trashed highlight is off its book page');
      await page.goto(base + '/trash');
      check((await page.getByText(passage2).count()) === 1, 'the trash lists the Calibre highlight');
      await shot('19c-trash-calibre.png');
      await page.click('button:has-text("restore")');
      await page.waitForURL(/\/trash$/);
      await page.goto(base + '/book/2');
      check((await page.locator('.highlight').count()) === before, 'restore puts it back on its book page');
    }

    // 12c. A capture link from the phone's share sheet fills the form in, through the login.
    // The passage is in the fragment, which the server never sees. It goes last, so an
    // unencoded & or + in it is not lost.
    const stranger = await browser.newContext();
    const capture = await stranger.newPage();
    const passage = `Shared from the phone: Tom & Jerry + 50% more, \u0151\nsecond line. ${'long '.repeat(2000)}end`;
    await capture.goto(`${base}/freeform#kind=other&title=Shared%20things&notes=a%20note&tags=phone&text=Shared%20from%20the%20phone:%20Tom & Jerry + 50% more, %C5%91%0Asecond line. ${'long '.repeat(2000)}end`);
    await capture.fill('input[name="username"]', authUser);
    await capture.fill('input[name="password"]', 'wrong');
    await capture.click('button:has-text("Log in")');
    await capture.waitForSelector('text=Wrong username or password.');
    await capture.fill('input[name="username"]', authUser);
    await capture.fill('input[name="password"]', authPassword);
    await capture.click('button:has-text("Log in")');
    await capture.waitForSelector('#freeform-text');
    check((await capture.inputValue('#freeform-text')) === passage, 'the capture link fills in the passage after logging in');
    check((await capture.inputValue('#freeform-title')) === 'Shared things', 'and the title');
    check((await capture.inputValue('#freeform-kind')) === 'other', 'and the type');
    check((await capture.inputValue('#freeform-notes')) === 'a note', 'and the note');
    await capture.screenshot({ path: join(paths.shots, '36-capture.png') });
    await capture.click('button:has-text("Add")');
    await capture.waitForURL(/\/freeform\?/);
    check((await capture.inputValue('#freeform-text')) === '', 'the form is empty after saving a capture');
    check((await capture.locator('text=Tom & Jerry + 50% more').count()) === 1, 'the capture is saved');
    check((await capture.locator('.highlight', { hasText: 'Tom & Jerry' }).getByRole('link', { name: 'phone' }).count()) === 1,
      'with its tag');
    const captured = capture.locator('.highlight', { hasText: 'Tom & Jerry' });
    await captured.locator('summary[aria-label="More actions"]').click();
    await captured.locator('[data-edit-link]').click();
    await capture.waitForSelector('#freeform-tags');
    check((await capture.inputValue('#freeform-tags')) === 'phone', 'the edit page starts with the tags');
    await capture.fill('#freeform-tags', 'kept, second');
    await capture.screenshot({ path: join(paths.shots, '36b-edit-tags.png') });
    await capture.click('button:has-text("Save")');
    await capture.waitForURL(/\/freeform$/);
    check((await captured.locator('.tag-row a').allInnerTexts()).join() === 'kept,second', 'saving replaces them');
    // Without a title the cursor waits there, the one thing left to type.
    await capture.goto(base + '/freeform#text=No%20title%20yet');
    await capture.reload();
    check((await capture.evaluate(() => document.activeElement.id)) === 'freeform-title', 'a capture without a title asks for it');
    await stranger.close();

    // 13. Tap a highlight's text to see it in the book: focused view with the surrounding text.
    const marked = () => page.locator('[data-excerpt] mark').innerText();
    await page.goto(base + '/book/2');
    await page.click('[data-context-url] >> text=Highlight with a note');
    await page.waitForURL(/\/focused\?.*context=1/);
    check((await marked()) === 'Highlight with a note', 'focused view marks the highlight in its context');
    check((await page.locator('text=A paragraph between the two highlights.').count()) === 1, 'context shows the surrounding text');
    check((await page.getByText('1 / 2', { exact: true }).count()) > 0, 'context has the focused view counter');
    await shot('11-context.png');
    await page.emulateMedia({ colorScheme: 'dark' });
    await shot('12-context-dark.png');
    await page.emulateMedia({ colorScheme: 'light' });

    // "show earlier" and "show later" add text in place: no page load, and the passage stays put.
    await page.evaluate(() => { window.samePage = true; });
    const markTop = () => page.locator('[data-excerpt] mark').evaluate((m) => m.getBoundingClientRect().top);
    for (const [button, side] of [['#context-later', 'later'], ['#context-earlier', 'earlier'], ['#context-earlier', 'earlier']]) {
      await page.locator(button).evaluate((link) => link.scrollIntoView({ block: 'center' }));
      const before = await markTop();
      const length = (await page.locator('[data-excerpt]').innerText()).length;
      const url = page.url();
      await page.click(button);
      await page.waitForURL((now) => now.href !== url && now.searchParams.has(side));
      check((await page.locator('[data-excerpt]').innerText()).length > length + 200, `show ${side} adds text`);
      const moved = (await markTop()) - before;
      check(Math.abs(moved) < 2, `show ${side} keeps the reading place (moved ${moved}px)`);
    }
    check(await page.evaluate(() => window.samePage === true), 'widening the context loads no new page');
    await shot('12b-context-wider.png');

    // The arrows, by tap or key, step through the book with the context still open.
    await page.click('#next-link');
    await page.waitForURL(/context=1/);
    await page.locator('[data-excerpt] mark', { hasText: 'Favorited highlight' }).waitFor();
    check(true, 'next arrow keeps the context open');
    await page.keyboard.press('ArrowLeft');
    await page.locator('[data-excerpt] mark', { hasText: 'Highlight with a note' }).waitFor();
    check(true, 'arrow key keeps the context open');

    // Tapping the marked passage hides the surrounding text, and tapping again shows it.
    await page.click('[data-excerpt] mark');
    await page.waitForURL((url) => !url.search.includes('context='));
    check((await page.locator('[data-excerpt]').count()) === 0, 'tapping the passage hides the context');
    await shot('11b-context-hidden.png');
    await page.click('[data-context-url] >> text=Highlight with a note');
    await page.waitForURL(/context=1/);

    // One "back" returns to the list, however much was done inside the view.
    await page.click('#context-back');
    await page.waitForURL(/\/book\/2/);
    check(true, 'back returns to the list in one step');

    // The timestamp opens the same view without the context.
    await page.locator('.highlight', { hasText: 'Highlight with a note' }).locator('a[href^="/focus/"]').click();
    await page.waitForURL(/\/focused/);
    check((await page.locator('[data-excerpt]').count()) === 0, 'timestamp opens focused view without context');

    // 14. Author names: the books list filters on them as you type, and search matches them on request.
    await page.goto(base + '/books');
    await page.fill('#books-search', 'örkény');
    const listed = page.locator('#books-list li:visible');
    check((await listed.count()) === 1 && (await listed.innerText()).includes('Book Two'), 'books list filters by author name');
    await shot('13-books-by-author.png');
    await page.fill('#books-search', 'ORKENY');
    check((await listed.count()) === 1 && (await listed.innerText()).includes('Book Two'), 'books list filter ignores case and accents');
    await page.fill('#books-search', 'bóók twö');
    check((await listed.count()) === 1, 'accents typed by mistake still match');
    await page.goto(base + '/search');
    await page.fill('#search-q', 'örkény');
    await page.check('#search-authors');
    await page.click('form button[type="submit"]');
    await page.waitForURL(/authors=1/);
    check((await page.locator('.highlight').count()) === 2, 'search matches author names when asked');
    await shot('14-search-by-author.png');

  // The book field's suggestions ignore accents and match authors and parts of titles.
  await page.goto(base + '/search');
  await page.locator('#search-book').pressSequentially('orkeny');
  const offered = page.locator('#suggestions [role="option"]');
  await offered.first().waitFor();
  check((await offered.count()) >= 1, 'the book field suggests books by an author typed without accents');
  await shot('57-suggestions.png');
  await page.keyboard.press('Escape');
  check(!(await page.locator('#suggestions').isVisible()), 'Escape closes the suggestions');
  await page.fill('#search-book', 'bóók tw');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  check((await page.inputValue('#search-book')) === 'Book Two', 'the keyboard picks a suggestion');
  await page.fill('#search-book', 'book tw');
  await offered.first().click();
  check((await page.inputValue('#search-book')) === 'Book Two', 'and so does a click');

    // 16. Search marks what matched, and a long result list is split into pages of 50.
    await page.goto(base + '/freeform');
    const token = await page.locator('meta[name="csrf-token"]').getAttribute('content');
    for (let n = 1; n <= 53; n++) {
      await context.request.post(base + '/freeform', {
        form: { csrf_token: token, kind: 'other', title: 'Many', text: `Paged passage number ${n}`, notes: '' },
      });
    }
    await page.goto(base + '/search?q=passage');
    check((await page.locator('.highlight mark').count()) === 50, 'search marks the match on each of 50 results');

    // A long list has buttons to its very top and bottom, and keys with a modifier stay the browser's.
    const jumpTop = page.locator('#jumpTop');
    const jumpBottom = page.locator('#jumpBottom');
    check(await jumpTop.isVisible() && await jumpBottom.isVisible(), 'a long list offers jumps to its ends');
    await jumpBottom.click();
    await page.waitForFunction(() => window.innerHeight + window.scrollY >= document.body.scrollHeight - 2);
    check(true, 'the bottom button reaches the very end');
    await page.locator('#prevHighlight').click();
    check(await page.locator('.highlight').last().evaluate((el) => el.classList.contains('highlight-current')),
      'from the bottom, up picks the last highlight');
    await jumpTop.click();
    await page.waitForFunction(() => window.scrollY === 0);
    check((await page.locator('.highlight-current').count()) === 0, 'the top button goes all the way up and unmarks');
    for (const key of ['Meta+ArrowUp', 'Meta+ArrowDown', 'Control+ArrowDown', 'Alt+ArrowUp']) {
      await page.evaluate(() => document.addEventListener('keydown', (e) => {
        if (e.key.startsWith('Arrow')) window.arrowTaken = e.defaultPrevented;
      }));
      await page.keyboard.press(key);
      check((await page.evaluate(() => window.arrowTaken)) === false, `${key} is left to the browser`);
    }
    await page.goto(base + '/');
    await page.waitForSelector('.highlight');
    check(!(await jumpTop.isVisible()) && !(await jumpBottom.isVisible()), 'a short list has no jump buttons');
    await page.goBack();
    await page.waitForSelector('.highlight mark');
    await shot('16-search-marks.png');
    await page.click('a[rel="next"]');
    await page.waitForURL(/page=2/);
    check((await page.locator('.highlight').count()) === 3, 'second page holds the rest');
    await page.screenshot({ path: join(paths.shots, '17-search-page-2.png') });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '18-search-page-2-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });

    // 16b. Focused view suggests passages from elsewhere that share unusual words, and opens one.
    const long = 'The lantern in the lighthouse had gone out. ' + 'Nobody on the shore noticed it for a while. '.repeat(12);
    for (const [title, text] of [
      ['Harbour Notes', 'The lighthouse keeper trimmed the lantern wick.'],
      ['Night Essays', long],
    ]) {
      await context.request.post(base + '/freeform', { form: { csrf_token: token, kind: 'other', title, text, notes: '' } });
    }
    await page.goto(base + '/search?q=trimmed');
    await page.locator('.highlight a[href^="/focus/"]').click();
    await page.waitForURL(/\/focused/);
    const related = page.locator('a[data-related]');
    check((await related.count()) === 1 && (await related.innerText()).includes('Night Essays'), 'focused view suggests a related passage from elsewhere');
    check((await related.innerText()).includes('Shares: '), 'it names the shared words');
    await shot('23-related.png');
    await page.emulateMedia({ colorScheme: 'dark' });
    await shot('24-related-dark.png');
    await page.emulateMedia({ colorScheme: 'light' });
    await related.click();
    await page.waitForURL(/annotation_id=ff-/);
    check((await page.locator('.highlight', { hasText: 'Night Essays' }).count()) === 1, 'tapping it opens that passage');
    check((await page.locator('a[data-related]', { hasText: 'Harbour Notes' }).count()) === 1, 'and suggests the way back');

    // 17. The navigation marks the current page and fits one line on a small phone,
    // with the less used links behind "more".
    await page.setViewportSize({ width: 375, height: 700 });
    await page.goto(base + '/books');
    const nav = page.locator('nav[data-main-nav]');
    check((await nav.locator('a[aria-current="page"]').innerText()) === 'books', 'navigation marks the current page');
    const rows = await nav.locator('a:visible, summary, button').evaluateAll(
      (items) => new Set(items.map((item) => Math.round(item.getBoundingClientRect().top))).size,
    );
    check(rows === 1, `navigation is one line on a 375px phone (got ${rows})`);
    const statsLink = nav.getByRole('link', { name: 'stats' });
    check(!(await statsLink.isVisible()), 'less used links are hidden until asked for');
    await nav.locator('summary').click();
    await statsLink.waitFor();
    await page.screenshot({ path: join(paths.shots, '20-more-menu.png') });
    await page.click('h2 >> nth=0');
    check(!(await statsLink.isVisible()), 'a tap elsewhere closes the menu');
    await nav.locator('summary').click();
    await page.keyboard.press('Escape');
    check(!(await statsLink.isVisible()), 'Escape closes the menu');
    await nav.locator('summary').click();
    await statsLink.click();
    await page.waitForURL(/\/stats/);
    check((await nav.locator('summary[data-current]').count()) === 1, '"more" is marked when the page is inside it');
    await page.emulateMedia({ colorScheme: 'dark' });
    await nav.locator('summary').click();
    await page.screenshot({ path: join(paths.shots, '21-more-menu-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });

    // 18. Stats cards lead to the pages behind their numbers, and favorites says how many there are.
    await page.goto(base + '/stats');
    await page.screenshot({ path: join(paths.shots, '25-stats-links.png') });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '26-stats-links-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });
    for (const [label, path] of [['Highlights', '/books'], ['Due for review', '/due'], ['Archived', '/archived'], ['Favorites', '/favorites']]) {
      await page.goto(base + '/stats');
      await page.click(`main a:has-text("${label} →")`);
      await page.waitForURL(base + path);
    }
    check(
      /^\d+ highlights? favorited across /.test(await page.locator('#favorites-summary').innerText()),
      'stats cards open their pages, and favorites counts what it lists',
    );
    await page.screenshot({ path: join(paths.shots, '27-favorites-summary.png') });

    const viewport = page.viewportSize();
    // 18b. Settings are saved on their page, and export downloads a file.
    await page.goto(base + '/settings');
    await page.fill('input[name="context_chars"]', '900');
    await page.getByRole('button', { name: 'save' }).click();
    await page.waitForURL(/saved=1/);
    check((await page.inputValue('input[name="context_chars"]')) === '900', 'a setting is saved');
    await page.screenshot({ path: join(paths.shots, '53-settings.png'), fullPage: true });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.setViewportSize({ width: 375, height: 800 });
    await page.screenshot({ path: join(paths.shots, '54-settings-phone-dark.png'), fullPage: true });
    await page.setViewportSize(viewport);
    await page.emulateMedia({ colorScheme: 'light' });
    // 18c. A theme picked there overrides the device's, and the text size applies to passages.
    const look = async (choices, scheme) => {
      await page.goto(base + '/settings');
      for (const [name, value] of Object.entries(choices)) await page.selectOption(`select[name="${name}"]`, value);
      await page.getByRole('button', { name: 'save' }).click();
      await page.waitForURL(/saved=1/);
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto(base + '/book/2');
      return page.evaluate(() => ({
        background: getComputedStyle(document.body).backgroundColor,
        size: getComputedStyle(document.querySelector('[data-highlight-text]')).fontSize,
      }));
    };
    const [dark, light] = ['rgb(15, 23, 42)', 'rgb(241, 245, 249)'];
    const forcedDark = await look({ theme: 'dark', text_size: 'larger' }, 'light');
    check(forcedDark.background === dark && forcedDark.size === '21px', 'dark and larger text, on a light device');
    await page.screenshot({ path: join(paths.shots, '56-forced-dark-larger.png') });
    check((await look({ theme: 'light' }, 'dark')).background === light, 'light, on a dark device');
    const auto = await look({ theme: 'auto', text_size: 'normal' }, 'dark');
    check(auto.background === dark && auto.size === '16px', '"follow the device" does, at the normal size');
    await page.emulateMedia({ colorScheme: 'light' });

    // A download goes without the header this browser logs in with, so log in through the
    // form, as a person does.
    const visitor = await browser.newContext();
    const exporter = await visitor.newPage();
    await exporter.goto(base + '/settings');
    await exporter.fill('input[name="username"]', authUser);
    await exporter.fill('input[name="password"]', authPassword);
    await exporter.click('form button[type="submit"]');
    await exporter.waitForURL(/\/settings/);
    const [download] = await Promise.all([
      exporter.waitForEvent('download'),
      exporter.getByRole('link', { name: 'Markdown' }).click(),
    ]);
    check(/^capsule-\d{4}-\d\d-\d\d\.md$/.test(download.suggestedFilename()), 'export downloads a dated file');
    check(readFileSync(await download.path(), 'utf8').startsWith('# Capsule export'), 'the file holds the export');
    await visitor.close();
    await page.goto(base + '/book/2');
    await page.screenshot({ path: join(paths.shots, '55-book-export.png') });

    // 19. A book page can be listed by position in the book, under chapter headings.
    await page.goto(base + '/book/2');
    const headings = page.locator('[data-chapter-heading]');
    const sortSwitch = page.locator('#book-sort');
    check((await headings.count()) === 0, 'a book page lists by date, without headings');
    await sortSwitch.getByRole('link', { name: 'by position in book' }).click();
    await page.waitForURL(/\/book\/2\?sort=position/);
    check((await headings.allInnerTexts()).join() === 'Chapter', 'by position, highlights sit under their chapter');
    check(
      (await sortSwitch.locator('a[aria-current]').innerText()) === 'by position in book',
      'the switch marks the order shown',
    );
    await page.screenshot({ path: join(paths.shots, '28-book-by-position.png') });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '29-book-by-position-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });
    await sortSwitch.getByRole('link', { name: 'by date highlighted' }).click();
    await page.waitForURL(/\/book\/2$/);
    check((await headings.count()) === 0, 'back to date order');

    // 19b. Focused view on a computer: f, r and a act on the highlight, the arrows move.
    await page.goto(base + '/focused?book_id=2&index=0');
    const keyed = await page.locator('.favorite-btn').getAttribute('data-annotation-id');
    const wasFavorite = Boolean(readState()[keyed]?.favorite);
    await page.keyboard.press('f');
    await page.waitForSelector(`.favorite-btn[data-is-favorite="${!wasFavorite}"]`, { timeout: 5000 });
    await page.keyboard.press('f');
    await page.waitForSelector(`.favorite-btn[data-is-favorite="${wasFavorite}"]`, { timeout: 5000 });
    check(true, 'f favorites and unfavorites');
    await page.keyboard.press('a');
    await page.waitForSelector('.archive-btn[data-is-archived="true"]', { state: 'attached', timeout: 5000 });
    await page.keyboard.press('a');
    await page.waitForSelector('.archive-btn[data-is-archived="false"]', { state: 'attached', timeout: 5000 });
    check(true, 'a archives and restores');
    // With a modifier the key belongs to the browser.
    await page.keyboard.press('Control+f');
    await page.waitForTimeout(300);
    check(Boolean(readState()[keyed]?.favorite) === wasFavorite, 'ctrl+f is left to the browser');
    await page.keyboard.press('r');
    await page.locator('.undo-read-btn').waitFor({ timeout: 5000 });
    check(true, 'r marks as read');
    await page.keyboard.press('ArrowRight');
    await page.getByText('2 / 2', { exact: true }).waitFor({ timeout: 5000 });
    check(true, 'the right arrow moves on');
    // The book's "focus" link now opens where that left off.
    await page.goto(base + '/books');
    await page.locator('#books-list li', { hasText: 'Book Two' }).locator('a', { hasText: 'focus' }).click();
    await page.getByText('2 / 2', { exact: true }).waitFor({ timeout: 5000 });
    check(true, 'focused view of a book resumes where it was left');

    // 19c. A review session goes through due highlights one at a time.
    const count = () => page.locator('#session-count').innerText();
    await page.goto(base + '/due');
    await page.click('text=Start review session');
    await page.locator('#session-count').waitFor();
    check((await count()) === '1 of 10', 'a session starts at 1 of 10');
    await page.screenshot({ path: join(paths.shots, '30-review.png') });
    const reviewed = await page.locator('#read-next').getAttribute('data-annotation-id');
    await page.click('#read-next');
    await page.locator('#session-count', { hasText: '2 of 10' }).waitFor();
    check(Boolean(readState()[reviewed]?.last_read), '"read, next" marks and moves on');
    await page.locator('#session-undo button').waitFor();
    await page.screenshot({ path: join(paths.shots, '31-review-undo.png') });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '32-review-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });
    await page.click('#session-undo button');
    await page.locator('#session-count', { hasText: '1 of 10' }).waitFor();
    check(!readState()[reviewed].last_read, 'undo takes it back and returns to that highlight');
    await page.keyboard.press('r');
    await page.locator('#session-count', { hasText: '2 of 10' }).waitFor({ timeout: 5000 });
    check(true, 'r is "read, next" in a session');
    await page.click('a[data-step="prev"]');
    await page.locator('#session-count', { hasText: '1 of 10' }).waitFor();
    check((await page.locator('#read-next').count()) === 0, 'going back does not offer to mark again');
    await page.goto(base + '/due');
    await page.click('text=Start review session');
    for (let n = 2; n <= 10; n++) {
      await page.click('a[data-step="next"]');
      await page.locator('#session-count', { hasText: `${n} of 10` }).waitFor();
    }
    await page.click('a[data-step="next"]');
    await page.locator('text=Session done').waitFor();
    check(true, 'skipping past the last one ends the session');
    await page.screenshot({ path: join(paths.shots, '33-review-done.png') });
    // Steps replace the history entry, so one "back" leaves the session.
    await page.goBack();
    check(new URL(page.url()).pathname === '/due', 'one "back" leaves the session');

    // A book can be reviewed on its own: what is due, or all of it.
    await page.goto(base + '/book/2');
    await page.getByRole('link', { name: 'Review all' }).waitFor();
    await page.screenshot({ path: join(paths.shots, '33b-book-review-buttons.png') });
    await page.click('text=Review all');
    await page.locator('#session-count', { hasText: '1 of 2' }).waitFor();
    await page.screenshot({ path: join(paths.shots, '33c-book-review.png') });
    await page.click('a[data-step="next"]');
    await page.locator('#session-count', { hasText: '2 of 2' }).waitFor();
    await page.keyboard.press('ArrowRight');
    await page.locator('text=Session done').waitFor();
    await page.screenshot({ path: join(paths.shots, '33d-book-review-done.png') });
    await page.goBack();
    check(new URL(page.url()).pathname === '/book/2', '"review all" steps through a book, and one "back" returns to it');

    // 19d. On a phone a swipe moves between highlights, in focused view and in a session.
    const touch = await browser.newContext({
      viewport: { width: 375, height: 700 }, hasTouch: true, isMobile: true,
      extraHTTPHeaders: { Authorization: `Basic ${Buffer.from(`${authUser}:${authPassword}`).toString('base64')}` },
    });
    const finger = await touch.newPage();
    finger.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
    const fingers = await touch.newCDPSession(finger);
    const swipe = async (fromX, toX, toY = 300) => {
      await fingers.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: fromX, y: 300 }] });
      for (const part of [0.5, 1]) {
        await fingers.send('Input.dispatchTouchEvent', {
          type: 'touchMove',
          touchPoints: [{ x: fromX + (toX - fromX) * part, y: 300 + (toY - 300) * part }],
        });
      }
      await fingers.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    };
    const at = (label) => finger.getByText(label, { exact: true }).waitFor({ timeout: 5000 });
    await finger.goto(base + '/focused?book_id=2&index=0');
    await swipe(300, 80);
    await at('2 / 2');
    await swipe(80, 300);
    await at('1 / 2');
    check(true, 'swiping left and right moves through focused view');
    const still = finger.url();
    await swipe(80, 300); // nothing before the first
    await swipe(300, 260); // too short
    await swipe(300, 180, 600); // mostly a scroll
    await swipe(370, 150); // from the edge, which is the phone's own "back"
    await finger.waitForTimeout(500);
    check(finger.url() === still, 'short, steep, edge and past-the-end swipes do nothing');
    // While the finger is down: the card follows it, an arrow says where it leads, and
    // the page neither scrolls nor grows wider.
    const touchAt = (type, x, y) =>
      fingers.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
    const drag = async (toX, toY = 300) => {
      await touchAt('touchStart', 200, 300);
      for (const part of [0.25, 0.5, 1]) await touchAt('touchMove', 200 + (toX - 200) * part, 300 + (toY - 300) * part);
    };
    const dragged = () => finger.evaluate(() => ({
      card: new DOMMatrix(getComputedStyle(document.querySelector('.highlight')).transform).m41,
      arrow: document.getElementById('swipe-arrow')?.dataset.direction ?? null,
      ready: document.getElementById('swipe-arrow')?.hasAttribute('data-ready') ?? false,
      scrolled: window.scrollY,
      fits: document.documentElement.scrollWidth <= window.innerWidth,
    }));
    await finger.setViewportSize({ width: 375, height: 300 }); // short, so that there is something to scroll
    check(await finger.getByText('1 / 2', { exact: true }).isVisible(), 'the drag starts on the first highlight');
    check((await dragged()).arrow === null, 'no arrow before a drag');
    await drag(170, 290);
    let now = await dragged();
    check(now.card === -30 && now.arrow === 'next' && !now.ready, `the card follows a drag, with an arrow (${now.card})`);
    check(now.scrolled === 0 && now.fits, 'a sideways drag neither scrolls nor widens the page');
    await touchAt('touchMove', 100, 200);
    await finger.screenshot({ path: join(paths.shots, '51-swipe.png') });
    await finger.emulateMedia({ colorScheme: 'dark' });
    await finger.screenshot({ path: join(paths.shots, '52-swipe-dark.png') });
    await finger.emulateMedia({ colorScheme: 'light' });
    now = await dragged();
    check(now.card === -100 && now.ready && now.scrolled === 0, 'far enough, the arrow gets stronger and the scroll stays locked');
    await touchAt('touchMove', 190, 300);
    await touchAt('touchEnd');
    await finger.waitForTimeout(400);
    now = await dragged();
    check(now.card === 0 && now.arrow === null && finger.url() === still, 'dragged back, the card returns and nothing changes');
    await drag(300);
    now = await dragged();
    check(now.card > 0 && now.card < 50 && now.arrow === null, 'with nothing further the card resists and shows no arrow');
    await touchAt('touchEnd');
    await finger.waitForTimeout(400); // the card springs back
    await drag(190, 150);
    now = await dragged();
    check(now.card === 0 && now.arrow === null, 'a vertical drag leaves the card alone');
    await touchAt('touchEnd');
    await finger.setViewportSize({ width: 375, height: 700 });
    await finger.goto(base + '/review');
    await swipe(300, 80);
    await finger.locator('#session-count', { hasText: '2 of 10' }).waitFor({ timeout: 5000 });
    check(true, 'swiping moves through a review session');
    await touch.close();

    // 19e. The card shows favorite and "mark as read"; the rest is in its "⋯" menu.
    await page.setViewportSize({ width: 375, height: 700 });
    await page.goto(base + '/book/2');
    const card = page.locator('.highlight').first();
    const openMenus = () => page.locator('details[data-menu][open]').count();
    check(await card.locator('.favorite-btn').isVisible() && await card.locator('.last-read-btn').isVisible()
      && !(await card.locator('.share-btn').isVisible()) && !(await card.locator('.archive-btn').isVisible()),
      'a card shows favorite and "mark as read", with the other actions tucked away');
    await card.locator('summary[aria-label="More actions"]').click();
    const box = await card.locator('details[data-menu] > div').boundingBox();
    check(await card.locator('.share-btn').isVisible() && box.x >= 0 && box.x + box.width <= 375,
      'the menu opens within a 375px screen');
    await page.screenshot({ path: join(paths.shots, '40-card-menu.png') });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '41-card-menu-dark.png') });
    await page.emulateMedia({ colorScheme: 'light' });
    await page.keyboard.press('Escape');
    check((await openMenus()) === 0, 'Escape closes the menu');
    await card.locator('summary[aria-label="More actions"]').click();
    await page.mouse.click(5, 690);
    check((await openMenus()) === 0, 'a tap elsewhere closes the menu');
    await page.setViewportSize({ width: 430, height: 900 });

    // 19e2. A note is added and edited from the menu, in place, and survives a reload.
    await page.goto(base + '/book/2');
    const plain = page.locator('.highlight', { hasNotText: 'Highlight with a note' }).first();
    await chooseFromMenu(plain, '.note-btn');
    await page.fill('#note-dialog textarea', 'Written in Capsule\nsecond line');
    await page.screenshot({ path: join(paths.shots, '43-note-dialog.png') });
    await page.click('#note-save');
    await plain.locator('[data-note-text]', { hasText: 'Written in Capsule' }).waitFor();
    check((await page.locator('#note-dialog[open]').count()) === 0, 'saving a note closes the editor');
    await page.reload();
    await chooseFromMenu(plain, '.note-btn');
    check((await page.inputValue('#note-dialog textarea')) === 'Written in Capsule\nsecond line',
      'the note is kept, and editing starts from it');
    await page.fill('#note-dialog textarea', '');
    await page.click('#note-save');
    await plain.locator('[data-note-text]').waitFor({ state: 'detached' });
    check((await plain.locator('.note-btn [data-label]').textContent()) === 'add note', 'an emptied note is removed');

    // 19e3. "copy text" in the menu puts the passage and where it is from on the clipboard.
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
    const copyFrom = async (card) => {
      await chooseFromMenu(card, '.copy-btn');
      await card.locator('[data-copy-status]', { hasText: 'copied' }).waitFor();
      return page.evaluate(() => navigator.clipboard.readText());
    };
    await page.goto(base + '/book/2');
    const noted = page.locator('.highlight', { hasText: 'Highlight with a note' });
    check(/^Highlight with a note\n\n— .*Book Two$/.test(await copyFrom(noted)),
      'copy takes the passage, author and title, without the note');
    check((await openMenus()) === 0, 'copying closes the menu');
    await page.screenshot({ path: join(paths.shots, '44-copied.png') });
    await noted.locator('[data-copy-status]').filter({ hasText: 'copied' }).waitFor({ state: 'detached' });
    await page.goto(base + '/freeform');
    await page.selectOption('#freeform-kind', 'other');
    await page.fill('#freeform-title', 'Sayings');
    await page.fill('#freeform-text', 'First line\nsecond line');
    await page.fill('#freeform-notes', 'A private note');
    await page.click('form button[type="submit"]');
    const saying = page.locator('.highlight', { hasText: 'First line' });
    check((await copyFrom(saying)) === 'First line\nsecond line\n\n— Sayings',
      'copy takes a freeform passage with its title, without the note');
    // Leaves the library as the later steps expect it.
    await chooseFromMenu(saying, 'a:has-text("edit highlight")');
    page.once('dialog', (dialog) => dialog.accept());
    await page.click('text=Move to trash');
    await saying.waitFor({ state: 'detached' });

    // 19f. A highlight can be shared as an image, drawn in the page.
    await page.goto(base + '/book/2');
    // Stands in for the phone's share sheet, which a headless browser doesn't have.
    await page.evaluate(() => {
      navigator.canShare = () => true;
      navigator.share = async ({ files: [file] }) => { window.shared = { name: file.name, type: file.type, size: file.size }; };
    });
    const preview = () => page.evaluate(async () => {
      const image = document.getElementById('share-preview');
      await image.decode();
      return { width: image.naturalWidth, height: image.naturalHeight, alt: image.alt };
    });
    // The image itself, to look at.
    const saveImage = async (name) => {
      const [download] = await Promise.all([page.waitForEvent('download'), page.click('#share-save')]);
      await download.saveAs(join(paths.shots, name));
      return download.suggestedFilename();
    };
    const openShare = async (card) => {
      await chooseFromMenu(card, '.share-btn');
      await page.locator('#share-dialog[open]').waitFor();
    };
    await openShare(page.locator('.highlight', { hasText: 'Highlight with a note' }));
    let image = await preview();
    check(image.width === 1080 && image.height >= 1080 && image.alt === 'Highlight with a note',
      'share draws an image of the passage');
    await page.screenshot({ path: join(paths.shots, '36-share-dialog.png') });
    check((await openMenus()) === 0, 'choosing from the menu closes it');
    check((await saveImage('37-share-image.png')) === 'highlight.png', 'the image can be saved');
    // The preview starts in the browser's theme, and either can be picked.
    const corner = () => page.evaluate(async () => {
      const image = document.getElementById('share-preview');
      await image.decode();
      const canvas = Object.assign(document.createElement('canvas'), { width: 1, height: 1 });
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0, 1, 1, 0, 0, 1, 1);
      return context.getImageData(0, 0, 1, 1).data[0];
    });
    const theme = () => page.locator('input[name="share-theme"]:checked').getAttribute('value');
    check((await theme()) === 'light' && (await corner()) > 200, 'the image starts in the light theme of the browser');
    await page.click('#share-dialog label:has-text("dark")');
    await page.waitForTimeout(500);
    check((await theme()) === 'dark' && (await corner()) < 60, 'the dark theme can be picked');
    await page.screenshot({ path: join(paths.shots, '42-share-dialog-picked-dark.png') });
    await page.click('#share-dialog label:has-text("light")');
    await page.waitForTimeout(500);
    check((await corner()) > 200, 'and the light one again');
    await page.click('#share-send');
    const shared = await page.waitForFunction(() => window.shared).then((handle) => handle.jsonValue());
    check(shared.type === 'image/png' && shared.size > 1000, '"share" hands the image to the share sheet');
    await page.click('#share-dialog button:has-text("close")');
    check((await page.locator('#share-dialog[open]').count()) === 0, 'the preview closes');

    // In focused view the keys must not move the page behind the preview, and the context
    // view shares the passage alone.
    await page.goto(base + '/focused?book_id=2&index=0&context=1');
    const behind = page.url();
    await openShare(page.locator('.highlight'));
    image = await preview();
    check(image.alt === 'Highlight with a note', 'the context view shares the passage, not its surroundings');
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(500);
    check(page.url() === behind, 'arrow keys leave the page alone while the preview is open');
    await page.keyboard.press('Escape');
    check((await page.locator('#share-dialog[open]').count()) === 0, 'Escape closes the preview');

    // A long passage with line breaks and an unbroken word grows the image; dark theme.
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.goto(base + '/freeform');
    await page.locator('[data-card-menu]').first().evaluate((menu) => {
      menu.dataset.shareText = 'Árvíztűrő tükörfúrógép, hosszú gondolat a lapról. '.repeat(60)
        + '\n\n' + 'x'.repeat(200);
    });
    await chooseFromMenu(page.locator('.highlight').first(), '.share-btn');
    await page.locator('#share-dialog[open]').waitFor();
    check((await theme()) === 'dark', 'in a dark browser the image starts dark');
    image = await preview();
    check(image.height > 1350, 'a long passage makes a taller image');
    await page.screenshot({ path: join(paths.shots, '38-share-dialog-long-dark.png') });
    await saveImage('39-share-image-long-dark.png');
    await page.keyboard.press('Escape');
    await page.emulateMedia({ colorScheme: 'light' });

    // 19g. The stats page shows the streak and a calendar of reading days.
    const past = readState();
    past['made-up'] = {
      history: [1, 3, 7, 12].flatMap((reads, i) => Array(reads).fill(Date.now() / 1000 - (i * 9 + 3) * 86400)),
    };
    writeFileSync(paths.state, JSON.stringify(past));
    await page.setViewportSize({ width: 375, height: 700 });
    await page.goto(base + '/stats');
    check((await page.locator('#streak').innerText()) === '1 day', 'reading today makes a streak of one day');
    const todayCell = page.locator('#reading-calendar [data-day]').last();
    check((await todayCell.getAttribute('data-level')) !== '0', 'today is filled in on the calendar');
    await todayCell.click();
    check(/: \d+ read$/.test(await page.locator('#calendar-readout').innerText()), 'tapping a day shows its count');
    check(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      'the calendar fits a 375px phone',
    );
    await page.screenshot({ path: join(paths.shots, '34-history.png'), fullPage: true });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.screenshot({ path: join(paths.shots, '35-history-dark.png'), fullPage: true });
    await page.emulateMedia({ colorScheme: 'light' });

    // A long link wraps, in a title and in a passage, instead of widening the page.
    const longLink = 'https://example.com/' + 'unbroken'.repeat(30);
    await page.goto(base + '/freeform');
    await page.selectOption('#freeform-kind', 'other');
    await page.fill('#freeform-title', longLink);
    await page.fill('#freeform-text', longLink);
    await page.click('form button[type="submit"]');
    await page.locator('.highlight', { hasText: longLink }).first().waitFor();
    check(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      'a long link wraps within a 375px phone',
    );
    await page.screenshot({ path: join(paths.shots, '50-long-link.png') });

    // Tags: typed on a card, gathered on a page of their own across books.
    const editTags = async (card) => {
      await card.locator('details[data-menu] summary').click();
      await card.locator('.edit-tags-btn').click();
      check(!(await card.locator('.edit-tags-btn').isVisible()), '"edit tags" closes the card menu');
    };
    const tagFirstCard = async (path, tag) => {
      await page.goto(base + path);
      const card = page.locator('.highlight').first();
      await editTags(card);
      await card.locator('.tag-form input').pressSequentially(tag);
      await page.keyboard.press('Enter');
      await card.locator('.tag-row a', { hasText: tag }).waitFor();
      return card;
    };
    const tagged = await tagFirstCard('/book/1', 'fathers and sons');
    check(await tagged.locator('.tag-form input').isVisible(), 'the tag field stays open for another tag');
    await shot('44-tag-card.png');
    await tagged.locator('.done-tags-btn').click();
    check(!(await tagged.locator('.tag-form input').isVisible()), '"done with tags" beside the tags closes the editor');
    check(
      (await tagged.locator('.edit-tags-btn [data-label]').textContent()) === 'edit tags',
      'and the card menu offers "edit tags" again',
    );

    // In focused view single letters are shortcuts, but not while typing a tag.
    await page.goto(base + '/book/2');
    const focusedId = await page.locator('.highlight .favorite-btn').first().getAttribute('data-annotation-id');
    const before = readState()[focusedId] ?? {};
    await tagFirstCard(`/focused?annotation_id=${focusedId}`, 'fathers and sons');
    const after = readState()[focusedId];
    check(
      Boolean(after.favorite) === Boolean(before.favorite) && Boolean(after.archived) === Boolean(before.archived),
      'typing a tag presses no shortcuts',
    );

    await page.goto(base + '/tags');
    await page.click('main a[data-tag="fathers and sons"]');
    await page.waitForURL(/\/tag\?name=/);
    check((await page.locator('.book-section').count()) === 2, 'the tag page gathers passages from two books');
    await page.setViewportSize({ width: 375, height: 700 });
    check(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      'the tag page fits a 375px phone',
    );
    await shot('45-tag-page.png');
    await page.emulateMedia({ colorScheme: 'dark' });
    const darkCard = page.locator('.highlight').first();
    await editTags(darkCard);
    await shot('46-tag-edit-dark.png');
    await darkCard.locator('.tag-remove-btn').click();
    await darkCard.locator('.tag-row a').waitFor({ state: 'detached' });
    await page.reload();
    check((await page.locator('.book-section').count()) === 1, 'a removed tag takes the passage off the page');
    await page.emulateMedia({ colorScheme: 'light' });

    // A whole tag is renamed, merged and deleted from its page.
    const manage = async () => page.click('summary:has-text("rename or delete")');
    const renameTo = async (name) => {
      await manage();
      await page.fill('input[name="new_name"]', name);
      await page.click('main button:has-text("rename")');
    };
    await renameTo('parents');
    await page.waitForURL(/\/tag\?name=parents/);
    check((await page.locator('main h2').innerText()) === 'parents', 'a renamed tag shows under its new name');
    await tagFirstCard('/book/1', 'family');
    await page.goto(base + '/tag?name=family');
    await renameTo('parents');
    check(/merges the two/.test(await page.locator('main').innerText()), 'renaming onto another tag asks first');
    await shot('47-tag-merge.png');
    await page.click('main button:has-text("merge")');
    await page.waitForURL(/\/tag\?name=parents/);
    await manage();
    await shot('48-tag-manage.png');
    await page.click('text=delete this tag');
    check(
      /removed from 2 highlights/.test(await page.locator('main').innerText()),
      'deleting a tag says how many highlights lose it',
    );
    await shot('49-tag-delete.png');
    await page.click('main button:has-text("delete tag")');
    await page.waitForURL(/\/tags$/);
    check((await page.locator('main a[data-tag="parents"]').count()) === 0, 'the deleted tag is gone');
    await page.setViewportSize({ width: 430, height: 900 });

    // 20. The latest digest is kept on the phone, and opens without a connection.
    network = await startNetwork(Number(readFileSync(paths.port, 'utf8')));
    const phone = await browser.newContext({ viewport: { width: 375, height: 700 }, permissions: ['notifications'] });
    const tab = await phone.newPage();
    tab.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
    // Logged in by cookie, as the home-screen app is, so the worker's own requests carry it.
    await tab.goto(network.url + '/digest/today');
    await tab.fill('input[name="username"]', authUser);
    await tab.fill('input[name="password"]', authPassword);
    await tab.click('form button[type="submit"]');
    await tab.waitForURL(/\/digest\/today/);
    const cdp = await phone.newCDPSession(tab);
    const registrations = [];
    cdp.on('ServiceWorker.workerRegistrationUpdated', (e) => registrations.push(...e.registrations));
    await cdp.send('ServiceWorker.enable');
    await tab.evaluate(async () => {
      await navigator.serviceWorker.register('/sw.js');
      await navigator.serviceWorker.ready;
    });
    // Polled from here: waitForFunction would take the promise itself as the answer.
    const saved = async () => {
      for (let tries = 0; tries < 100; tries++) {
        if (await tab.evaluate(async () => Boolean(await caches.match('/offline/digest')))) return true;
        await tab.waitForTimeout(100);
      }
      return false;
    };
    check(await saved(), 'installing the worker saves the digest');

    // The notification arriving saves it too, so it is there before it is tapped.
    const digestDay = Object.keys(JSON.parse(readFileSync(paths.digests, 'utf8'))).sort().at(-1);
    await tab.evaluate(async () => Promise.all((await caches.keys()).map((key) => caches.delete(key))));
    const registration = registrations.find((r) => r.scopeURL === network.url + '/');
    await cdp.send('ServiceWorker.deliverPushMessage', {
      origin: network.url,
      registrationId: registration.registrationId,
      data: JSON.stringify({ title: 'Capsule digest', body: 'Test', url: `/digest/${digestDay}` }),
    });
    check(await saved(), 'a push notification saves the digest');

    // Looking at an older day must not replace the saved copy.
    await tab.goto(network.url + '/digest/today');
    const todayLabel = await tab.locator('h2').innerText();
    const onlineCount = await tab.locator('.highlight').count();
    await tab.goto(network.url + '/digest/2026-01-02');
    // A subscribed device, as far as the page can tell: headless Chromium can't subscribe for real.
    await tab.addInitScript(() => {
      if (!navigator.serviceWorker) return; // the browser's own error page, further down
      Object.defineProperty(Notification, 'permission', { get: () => 'granted' });
      navigator.serviceWorker.getRegistration = async () => ({
        pushManager: {
          getSubscription: async () => {
            const key = document.getElementById('push-panel').dataset.publicKey.replace(/-/g, '+').replace(/_/g, '/');
            return {
              options: { applicationServerKey: Uint8Array.from(atob(key), (c) => c.charCodeAt(0)) },
              toJSON: () => ({ endpoint: 'https://push.invalid/offline', keys: { p256dh: 'a', auth: 'b' } }),
            };
          },
        },
      });
    });
    await network.stop();
    for (const path of [`/digest/${digestDay}`, '/digest/today']) {
      await tab.goto(network.url + path);
      check(
        (await tab.locator('h2').innerText()) === todayLabel && (await tab.locator('.highlight').count()) === onlineCount,
        `without a connection ${path} shows the latest digest`,
      );
      check(await tab.locator('[data-offline-note]').isHidden(), `${path} has no offline line`);
    }
    // The home-screen icon opens the front page, which is never saved itself.
    await tab.goto(network.url + '/');
    check(
      (await tab.locator('h2').innerText()) === todayLabel && (await tab.locator('.highlight').count()) === onlineCount,
      'without a connection the front page shows the latest digest',
    );
    check(await tab.locator('[data-offline-note]').isVisible(), 'and says that it is offline');
    await tab.screenshot({ path: join(paths.shots, '22b-offline-home.png'), fullPage: true });
    await tab.goto(network.url + '/digest/today');
    await tab.waitForFunction(() => document.querySelector('img').complete);
    check(
      await tab.evaluate(() => typeof postHeaders === 'function'
        && getComputedStyle(document.querySelector('nav')).backgroundColor !== 'rgba(0, 0, 0, 0)'
        && document.querySelector('img').naturalWidth > 0),
      'the saved digest has its style, script and picture',
    );
    await tab.locator('#push-status', { hasText: 'Daily notifications are on' }).waitFor({ timeout: 5000 });
    check(true, 'being offline is not reported as a notification failure');
    await tab.screenshot({ path: join(paths.shots, '22-offline-digest.png'), fullPage: true });
    const offlineCard = tab.locator('.highlight').first();
    await offlineCard.locator('summary[aria-label="More actions"]').click();
    await offlineCard.locator('.share-btn').click();
    await tab.locator('#share-dialog[open]').waitFor({ timeout: 5000 });
    check(true, 'a card menu fills and shares without a connection');
    await tab.keyboard.press('Escape');
    const older = await tab.goto(network.url + '/digest/2026-01-02').then(() => 'shown', () => 'failed');
    check(older === 'failed', 'an older day is not answered with the latest one');
    await phone.close();

    // 21. Logging out ends the session and takes the saved digest off the device.
    network = await startNetwork(Number(readFileSync(paths.port, 'utf8')));
    const leaving = await browser.newContext({ viewport: { width: 375, height: 700 } });
    const out = await leaving.newPage();
    out.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
    await out.goto(network.url + '/digest/today');
    await out.fill('input[name="username"]', authUser);
    await out.fill('input[name="password"]', authPassword);
    await out.click('form button[type="submit"]');
    await out.waitForURL(/\/digest\/today/);
    await out.evaluate(async () => {
      await navigator.serviceWorker.register('/sw.js');
      await navigator.serviceWorker.ready;
    });
    const hasCopy = () => out.evaluate(async () => Boolean(await caches.match('/offline/digest')));
    const becomes = async (wanted) => {
      for (let tries = 0; tries < 100; tries++) {
        if ((await hasCopy()) === wanted) return true;
        await out.waitForTimeout(100);
      }
      return false;
    };
    check(await becomes(true), 'the digest is saved before logging out');
    await out.reload(); // so the worker controls the page
    await out.click('#more-menu summary');
    await out.screenshot({ path: join(paths.shots, '50-logout-menu.png') });
    await out.click('#more-menu button:has-text("log out")');
    await out.waitForURL(/\/login$/);
    check(await becomes(false), 'logging out removes the saved digest');
    await out.goto(network.url + '/books');
    check(/\/login\?next=/.test(out.url()), 'after logging out, pages ask for the login again');
    await leaving.close();
  } finally {
    await network?.stop();
    await browser.close();
  }

  // Any browser error (page exception or console error) fails the run.
  if (problems.length) {
    throw new Error(`browser saw problems:\n  ${problems.join('\n  ')}`);
  }
  console.log(`smoke: all checks passed. screenshots in ${paths.shots}`);
}

const commands = {
  up,
  down: async () => down(),
  smoke,
  run: async () => {
    // Outside the try: if up() refuses, the running server is not ours to stop.
    await up();
    try {
      await smoke();
    } finally {
      down();
    }
  },
};

const cmd = process.argv[2];
if (!commands[cmd]) {
  console.error(`usage: driver.mjs <${Object.keys(commands).join('|')}>`);
  process.exit(2);
}
try {
  await commands[cmd]();
} catch (err) {
  console.error(err.message);
  process.exitCode = 1;
}
