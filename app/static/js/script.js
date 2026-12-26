// Every POST must send the per-session CSRF token from the <meta> tag in base.html.
function postHeaders() {
    return { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content };
}

// Shown when a save fails, so the user knows the change did not stick.
function reportSaveFailure(error) {
    console.error('Save failed:', error);
    alert('Could not save that change. Reload the page and try again.');
}

// The read button's text and hover date, from the server's answer. Both are null when unread.
function showReadTime(btn, data) {
    btn.querySelector('.last-read').textContent = data.display || 'mark as read';
    if (data.title) btn.title = data.title;
    else btn.removeAttribute('title');
}

// How long a "mark as read" can be taken back from the page.
const UNDO_MILLISECONDS = 10000;

// Shows "undo" next to the read time for a few seconds. The mark button stays off meanwhile.
function offerUndo(btn, markedAt) {
    const undo = document.createElement('button');
    undo.type = 'button';
    undo.textContent = 'undo';
    undo.className = 'undo-read-btn px-1 text-sm underline text-sky-700 dark:text-sky-400';

    const close = () => {
        undo.remove();
        btn.disabled = false;
    };
    const timer = setTimeout(close, UNDO_MILLISECONDS);

    undo.addEventListener('click', () => {
        // Don't let the offer expire while the request is out.
        clearTimeout(timer);
        undo.disabled = true;
        const body = new URLSearchParams({ marked_at: markedAt });
        fetch(`/undo_last_read/${btn.dataset.annotationId}`, { method: 'POST', headers: postHeaders(), body })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => showReadTime(btn, data))
            .catch(reportSaveFailure)
            .finally(close);
    });
    btn.after(undo);
}

// Drop-down menus: "more" in the navigation bar and "⋯" on each highlight card. <details>
// opens and closes them from their own button; a tap elsewhere or Escape closes them too,
// and so does choosing something marked data-menu-item. pointerdown, because iOS doesn't
// send clicks on plain text up to the document.
function closeMenus(keep) {
    document.querySelectorAll('details[data-menu][open]').forEach((menu) => {
        if (keep && menu.contains(keep)) return;
        // Focus must not be left on something that is now hidden.
        if (menu.contains(document.activeElement)) menu.querySelector('summary').focus();
        menu.open = false;
    });
}
document.addEventListener('pointerdown', (event) => closeMenus(event.target));
document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeMenus();
});
document.addEventListener('click', (event) => {
    if (event.target.closest('[data-menu-item]')) closeMenus();
});

// A card's "⋯" menu is empty until it is first opened: the actions are on the page once, in a
// template, and take what they act on from the card. No request, so the saved digest has them.
function cardNote(card) {
    return [...card.querySelectorAll('[data-note-text], [data-capsule-note]')]
        .map(note => note.textContent).join('\n\n');
}

function fillCardMenu(menu) {
    if (menu.querySelector(':scope > div')) return;
    const items = document.getElementById('card-menu-template').content.cloneNode(true);
    const { annotationId, archived, calibreUrl, editUrl } = menu.dataset;
    items.querySelectorAll('.note-btn, .archive-btn, .delete-btn').forEach((button) => {
        button.dataset.annotationId = annotationId;
    });
    items.querySelector('.note-btn [data-label]').textContent =
        cardNote(menu.closest('.highlight')) ? 'edit note' : 'add note';
    const archive = items.querySelector('.archive-btn');
    archive.dataset.isArchived = archived;
    archive.querySelector('[data-label]').textContent = archived === 'true' ? 'unarchive' : 'archive';
    [['[data-calibre-link]', calibreUrl], ['[data-edit-link]', editUrl]].forEach(([selector, url]) => {
        const link = items.querySelector(selector);
        if (url) link.href = url;
        else link.remove();
    });
    menu.append(items);
}

// Runs before the menu opens, for a tap and for Enter alike.
document.addEventListener('click', (event) => {
    const summary = event.target.closest('[data-card-menu] > summary');
    if (summary) fillCardMenu(summary.parentElement);
});

// The passage a card's copy or share button stands for, and where it is from.
function cardPassage(button) {
    const { title, author, shareText } = button.closest('[data-card-menu]').dataset;
    const text = shareText
        ?? button.closest('.highlight').querySelector('[data-highlight-text]').textContent.trim();
    return { text, title, author };
}

const COPIED_MILLISECONDS = 1500;

document.addEventListener('click', (event) => {
    const button = event.target.closest('.copy-btn');
    if (!button) return;
    const { text, title, author } = cardPassage(button);
    const status = button.closest('.highlight').querySelector('[data-copy-status]');
    // navigator.clipboard is missing on plain http, such as a phone on the dev server.
    Promise.resolve()
        .then(() => navigator.clipboard.writeText(`${text}\n\n— ${[author, title].filter(Boolean).join(', ')}`))
        .then(() => {
            status.textContent = 'copied';
            setTimeout(() => { status.textContent = ''; }, COPIED_MILLISECONDS);
        })
        .catch((error) => {
            console.error('Copy failed:', error);
            alert('Could not copy. Select the text and copy it by hand.');
        });
});

// A form with data-confirm asks before it is sent. For what can't be undone.
document.addEventListener('submit', function(e) {
    const question = e.target.dataset.confirm;
    if (question && !confirm(question)) e.preventDefault();
});

// Favorite and last read toggle event listeners
document.addEventListener('click', function(e) {
    if (e.target.closest('.favorite-btn')) {
        const btn = e.target.closest('.favorite-btn');

        // No confirm(): pressing the button again undoes it.
        fetch(`/toggle_favorite/${btn.dataset.annotationId}`, { method: 'POST', headers: postHeaders() })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => {
                // Use the stored state from the server, not the state this page had when it loaded.
                btn.dataset.isFavorite = data.is_favorite ? 'true' : 'false';
                btn.setAttribute('aria-pressed', btn.dataset.isFavorite);
                btn.querySelector('svg').style.fill = data.is_favorite ? 'currentColor' : 'none';
            })
            .catch(reportSaveFailure);
    }

    // No confirm(): the card only dims, and pressing the button again undoes it.
    // The highlight leaves (or returns to) the lists on the next page load.
    if (e.target.closest('.archive-btn')) {
        const btn = e.target.closest('.archive-btn');

        fetch(`/toggle_archived/${btn.dataset.annotationId}`, { method: 'POST', headers: postHeaders() })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => showArchived(btn, data.is_archived))
            .catch(reportSaveFailure);
    }

    if (e.target.closest('.last-read-btn')) {
        const btn = e.target.closest('.last-read-btn');
        const annotationId = btn.dataset.annotationId;
        // Off until the offer to undo closes, so a double tap can't count as two reads.
        btn.disabled = true;

        fetch(`/update_last_read/${annotationId}`, { method: 'POST', headers: postHeaders() })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => {
                // Formatted by the server with the same helpers as the page, so they agree.
                showReadTime(btn, data);
                offerUndo(btn, data.new_timestamp);
            })
            .catch(error => {
                btn.disabled = false;
                reportSaveFailure(error);
            });
    }
});

// Tags. "edit tags" opens a card's tag row; a change answers with the row's new contents.
function changeTags(row, action, fields) {
    return fetch(`/tags/${action}/${row.dataset.annotationId}`, {
        method: 'POST', headers: postHeaders(), body: new URLSearchParams(fields),
    })
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            return response.json();
        })
        .then(data => {
            row.innerHTML = data.html;
            document.getElementById('tag-options').replaceChildren(...data.known_tags.map(tag => new Option(tag)));
            // Ready for the next one.
            if (row.hasAttribute('data-editing')) row.querySelector('input').focus();
        })
        .catch(reportSaveFailure);
}

// Opens or closes a card's tag editor. The menu item says which it will do next.
function toggleTagEditor(card) {
    const row = card.querySelector('.tag-row');
    const editing = row.toggleAttribute('data-editing');
    card.querySelector('.edit-tags-btn [data-label]').textContent = editing ? 'done with tags' : 'edit tags';
    if (editing) row.querySelector('input').focus();
}

document.addEventListener('click', function(e) {
    const toggle = e.target.closest('.edit-tags-btn, .done-tags-btn');
    if (toggle) {
        const card = toggle.closest('.highlight');
        toggleTagEditor(card);
        // The button beside the tags hides itself, so focus moves to the card's menu.
        if (toggle.matches('.done-tags-btn')) card.querySelector('details[data-menu] summary').focus();
    }

    const remove = e.target.closest('.tag-remove-btn');
    if (remove) changeTags(remove.closest('.tag-row'), 'remove', { tag: remove.dataset.tag });
});

document.addEventListener('submit', function(e) {
    const form = e.target.closest('.tag-form');
    if (!form) return;
    e.preventDefault();
    const button = form.querySelector('button');
    button.disabled = true; // off until the answer replaces the form
    changeTags(form.closest('.tag-row'), 'add', { tags: form.elements.tags.value })
        .finally(() => { button.disabled = false; });
});

// A card's "delete": asks, then moves the highlight to the trash. The card stays in place,
// saying so, since a reload would draw other highlights on the front page.
document.addEventListener('click', function(e) {
    const btn = e.target.closest('.delete-btn');
    if (!btn || !confirm('Move this highlight to the trash? You can restore it from there.')) return;
    const card = btn.closest('.highlight');
    fetch(`/trash/add/${btn.dataset.annotationId}`, { method: 'POST', headers: postHeaders() })
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const notice = document.createElement('p');
            notice.className = 'text-slate-500 dark:text-slate-400';
            const link = document.createElement('a');
            link.href = '/trash';
            link.className = 'underline';
            link.textContent = 'trash';
            notice.append('Moved to the ', link, '.');
            card.replaceChildren(notice);
        })
        .catch(reportSaveFailure);
});

// Dim a card that no longer belongs to the list it is in: archived in a normal list,
// or unarchived in an archived one (the archived page, or focused view with archived=1).
function showArchived(btn, isArchived) {
    btn.dataset.isArchived = isArchived ? 'true' : 'false';
    btn.querySelector('[data-label]').textContent = isArchived ? 'unarchive' : 'archive';
    const inArchivedList = window.location.pathname === '/archived'
        || new URLSearchParams(window.location.search).get('archived') === '1';
    const removed = isArchived !== inArchivedList;
    btn.closest('.highlight').classList.toggle('opacity-50', removed);
}

// Tapping a highlight's text opens it in context, and tapping it there closes the context.
// Not when the tap ends a text selection.
function openContext(element) {
  if (window.getSelection().toString()) return;
  // In focused view this only changes how the highlight is shown, so "back" skips it.
  if (window.location.pathname === '/focused') window.location.replace(element.dataset.contextUrl);
  else window.location.href = element.dataset.contextUrl;
}

// Listened for on the document: "show earlier" and "show later" replace the marked passage.
document.addEventListener('click', (event) => {
  const element = event.target.closest('[data-context-url]');
  if (element) openContext(element);
});
document.addEventListener('keydown', (event) => {
  const element = event.target.closest('[data-context-url]');
  if (element && event.key === 'Enter') openContext(element);
});

function toggleChapterName(element) {
    const chapterName = element.previousElementSibling;
    chapterName.classList.toggle('hidden');
}

// "Favorites only": the star in the navigation bar, and "show all" on the views it narrows.
document.addEventListener('click', function(e) {
    const btn = e.target.closest('#favorites-only, #favorites-off');
    if (!btn) return;
    const on = btn.id === 'favorites-only' && btn.getAttribute('aria-pressed') !== 'true';

    fetch('/favorites_only', { method: 'POST', headers: postHeaders(), body: new URLSearchParams({ on: on ? '1' : '0' }) })
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            // Replaced, so one "back" still leaves a session or focused view.
            if (btn.dataset.next) location.replace(btn.dataset.next);
            else location.reload();
        })
        .catch(reportSaveFailure);
});

// Capture links
//////////////////
// The phone's share sheet opens /freeform#kind=…&title=…&notes=…&tags=…&text=… (see documentation/product/description/highlights.md).
// The passage is in the fragment, which never reaches the server: no limit on its length,
// and it stays out of the access log. text comes last and runs to the end, so an & or +
// that wasn't encoded doesn't cut it short.
function decodeFragment(value) {
    // A stray % (as in "50% off") is kept as it is.
    return value.replace(/(%[0-9a-f]{2})+/gi, encoded => {
        try {
            return decodeURIComponent(encoded);
        } catch (error) {
            return encoded;
        }
    });
}

function captureFields(fragment) {
    const fields = {};
    let rest = fragment.replace(/^#/, '');
    while (rest) {
        const end = rest.startsWith('text=') ? -1 : rest.indexOf('&');
        const pair = end === -1 ? rest : rest.slice(0, end);
        rest = end === -1 ? '' : rest.slice(end + 1);
        const equals = pair.indexOf('=');
        if (equals > 0) fields[pair.slice(0, equals)] = decodeFragment(pair.slice(equals + 1));
    }
    return fields;
}

document.addEventListener('DOMContentLoaded', function() {
    // The login form keeps the fragment, so a capture survives having to log in first.
    const login = document.querySelector('form[data-keep-fragment]');
    if (login) login.action += window.location.hash;

    const form = document.querySelector('form[data-capture]');
    if (!form) return;
    const fields = captureFields(window.location.hash);
    if (!fields.text) return;
    for (const name of ['kind', 'title', 'text', 'notes', 'tags']) {
        // An unknown type would leave the list with nothing picked.
        if (!fields[name] || (name === 'kind' && !['book', 'other'].includes(fields[name]))) continue;
        form.elements[name].value = fields[name];
    }
    if (!fields.title) form.elements.title.focus();
});

// Filter dropdown
//////////////////
// Not every page has the filter menu (see base.html), so each element is checked before use.
document.addEventListener('DOMContentLoaded', function() {
    const filterButton = document.getElementById('filter-menu-button');
    const filterMenu = document.getElementById('filter-menu');
    const applyFiltersButton = document.getElementById('apply-filters');

    if (!filterButton || !filterMenu || !applyFiltersButton) return;

    filterButton.addEventListener('click', function() {
        filterMenu.classList.toggle('hidden');
    });

    // The choice goes into this page's address, so links to other pages don't take it along.
    applyFiltersButton.addEventListener('click', function() {
        const url = new URL(location.href);
        ['read', 'fav'].forEach((name) => {
            // The favorite choice is missing where "favorites only" decides it.
            const value = document.querySelector(`input[name="${name}"]:checked`)?.value;
            if (value === undefined) return;
            if (value === 'off') url.searchParams.delete(name);
            else url.searchParams.set(name, value);
        });
        url.searchParams.delete('page'); // the result pages are counted after filtering
        location.assign(url);
    });

    // Close the dropdown when clicking outside of it
    document.addEventListener('click', function(event) {
        if (!filterButton.contains(event.target) && !filterMenu.contains(event.target)) {
            filterMenu.classList.add('hidden');
        }
    });
});

// Suggestions
//////////////
// The browser's own drop-down for a list="…" field can't ignore accents, so the field is
// given this one instead, fed by the same <datalist>. An option matches on its value or
// its data-also (a book's authors), anywhere in either. In a tags field only the tag
// being typed, after the last comma, is matched and replaced.
const SUGGESTION_LIMIT = 50;
const suggestions = document.createElement('ul');
suggestions.id = 'suggestions';
suggestions.setAttribute('role', 'listbox');
suggestions.className = 'hidden absolute z-30 overflow-y-auto max-h-60 py-1 bg-white rounded border shadow-lg '
    + 'border-slate-300 text-slate-700 dark:bg-slate-800 dark:border-sky-900 dark:text-sky-100';
let suggestFor = null; // the field the list is open under

// Taken over before the browser would show its own. Fields added later are caught on focus.
function takeSuggestions(input) {
    if (!input.matches?.('input[list]')) return;
    input.dataset.suggest = input.getAttribute('list');
    input.removeAttribute('list');
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-expanded', 'false');
}
document.querySelectorAll('input[list]').forEach(takeSuggestions);

function closeSuggestions() {
    suggestions.classList.add('hidden');
    suggestFor?.setAttribute('aria-expanded', 'false');
    suggestFor?.removeAttribute('aria-activedescendant');
    suggestFor = null;
}

// What the field holds before the part being completed, and that part.
function typed(input) {
    const cut = input.name === 'tags' ? input.value.lastIndexOf(',') + 1 : 0;
    return [input.value.slice(0, cut), input.value.slice(cut).trim()];
}

function showSuggestions(input) {
    const [before, part] = typed(input);
    const query = foldText(part);
    const taken = new Set(before.split(',').map(tag => foldText(tag.trim())));
    const found = [...(document.getElementById(input.dataset.suggest)?.options || [])]
        .filter(option => !taken.has(foldText(option.value))
            && `${foldText(option.value)}\n${foldText(option.dataset.also || '')}`.includes(query))
        .slice(0, SUGGESTION_LIMIT);
    closeSuggestions();
    // Nothing to offer once the only match is what is already there.
    if (!found.length || (found.length === 1 && found[0].value === part)) return;
    suggestions.replaceChildren(...found.map((option, i) => {
        const item = document.createElement('li');
        item.id = `suggestion-${i}`;
        item.setAttribute('role', 'option');
        item.className = 'px-3 py-2 cursor-pointer break-words hover:bg-sky-100 aria-selected:bg-sky-100 '
            + 'dark:hover:bg-sky-950 dark:aria-selected:bg-sky-950';
        item.textContent = option.value;
        return item;
    }));
    if (!suggestions.isConnected) document.body.append(suggestions);
    const box = input.getBoundingClientRect();
    suggestions.style.left = `${box.left + window.scrollX}px`;
    suggestions.style.top = `${box.bottom + window.scrollY + 4}px`;
    suggestions.style.width = `${box.width}px`;
    suggestions.classList.remove('hidden');
    suggestions.scrollTop = 0;
    input.setAttribute('aria-expanded', 'true');
    suggestFor = input;
}

function pickSuggestion(item) {
    const input = suggestFor;
    const [before] = typed(input);
    input.value = before ? `${before} ${item.textContent}` : item.textContent;
    closeSuggestions();
}

document.addEventListener('focusin', event => takeSuggestions(event.target));
document.addEventListener('focusout', event => {
    if (event.target === suggestFor) closeSuggestions();
});
['input', 'click'].forEach(type => document.addEventListener(type, event => {
    if (event.target.matches('input[data-suggest]')) showSuggestions(event.target);
}));
// Keeps the focus in the field while an option is pressed.
suggestions.addEventListener('mousedown', event => event.preventDefault());
suggestions.addEventListener('click', event => {
    const item = event.target.closest('[role="option"]');
    if (item) pickSuggestion(item);
});
// Before the page's own key handlers, so Escape closes only the list.
document.addEventListener('keydown', event => {
    if (!suggestFor || event.target !== suggestFor) return;
    const items = [...suggestions.children];
    const at = items.findIndex(item => item.getAttribute('aria-selected') === 'true');
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const next = event.key === 'ArrowDown' ? (at + 1) % items.length : (Math.max(at, 0) - 1 + items.length) % items.length;
        items[at]?.removeAttribute('aria-selected');
        items[next].setAttribute('aria-selected', 'true');
        items[next].scrollIntoView({ block: 'nearest' });
        suggestFor.setAttribute('aria-activedescendant', items[next].id);
    } else if (event.key === 'Enter' && at >= 0) {
        pickSuggestion(items[at]);
    } else if (event.key === 'Escape') {
        closeSuggestions();
    } else {
        if (event.key === 'Enter') closeSuggestions();
        return;
    }
    event.preventDefault();
    event.stopPropagation();
}, true);

// Books page search
////////////////////
// Filters the book list as you type. Only #books-list is touched, so the flashback and recently annotated sections are unaffected.
// Text without case or accents, so "Orkeny" finds "Örkény". The same rule as fold_text in utils.py.
const PLAIN_LETTERS = { 'ß': 'ss', 'ł': 'l', 'ø': 'o', 'đ': 'd', 'æ': 'ae', 'œ': 'oe' };
function foldText(text) {
  return text.toLowerCase().normalize('NFKD').replace(/\p{M}/gu, '')
    .replace(/[ßłøđæœ]/g, letter => PLAIN_LETTERS[letter]);
}

const booksSearch = document.getElementById('books-search');
if (booksSearch) {
  booksSearch.addEventListener('input', () => {
    const query = foldText(booksSearch.value.trim());
    let shown = 0;
    document.querySelectorAll('#books-list li').forEach(item => {
      const match = foldText(item.dataset.title).includes(query) || foldText(item.dataset.author).includes(query);
      item.classList.toggle('hidden', !match);
      if (match) shown++;
    });
    document.getElementById('books-no-match').classList.toggle('hidden', shown > 0);
  });
}

// Review session
/////////////////
// Steps replace the history entry, so one "back" leaves the session.
document.querySelectorAll('[data-session-link]').forEach((link) => {
  link.addEventListener('click', (event) => {
    event.preventDefault();
    location.replace(link.href);
  });
});

// "read, next" moves on at once, so the offer to undo waits on the following page.
const UNDO_KEY = 'capsule-session-undo';

const readNext = document.getElementById('read-next');
if (readNext) {
  readNext.addEventListener('click', () => {
    readNext.disabled = true;
    const annotationId = readNext.dataset.annotationId;
    fetch(`/update_last_read/${annotationId}`, { method: 'POST', headers: postHeaders() })
      .then(response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      })
      .then(data => {
        const mark = { annotationId, markedAt: data.new_timestamp, back: location.href, time: Date.now() };
        sessionStorage.setItem(UNDO_KEY, JSON.stringify(mark));
        location.replace(readNext.dataset.next);
      })
      .catch(error => {
        readNext.disabled = false;
        reportSaveFailure(error);
      });
  });
}

const sessionUndo = document.getElementById('session-undo');
if (sessionUndo) {
  const mark = JSON.parse(sessionStorage.getItem(UNDO_KEY) || 'null');
  sessionStorage.removeItem(UNDO_KEY);
  const left = mark ? mark.time + UNDO_MILLISECONDS - Date.now() : 0;
  if (left > 0) {
    sessionUndo.classList.remove('hidden');
    const button = sessionUndo.querySelector('button');
    const timer = setTimeout(() => sessionUndo.classList.add('hidden'), left);
    button.addEventListener('click', () => {
      clearTimeout(timer);
      button.disabled = true;
      const body = new URLSearchParams({ marked_at: mark.markedAt });
      fetch(`/undo_last_read/${mark.annotationId}`, { method: 'POST', headers: postHeaders(), body })
        .then(response => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          location.replace(mark.back);
        })
        .catch(reportSaveFailure);
    });
  }
}

// Share a highlight as an image
////////////////////////////////
// The card is drawn here on a canvas, so it needs nothing from the server and works on
// the saved digest too.
function dialogIsOpen() {
    return document.querySelector('dialog[open]') !== null;
}

const SHARE_WIDTH = 1080;
const SHARE_MARGIN = 100;
const SHARE_TEXT_SIZES = [56, 48, 42, 36, 32]; // the largest that keeps the image at 4:5 or wider
const SHARE_SERIF = 'Charter, Georgia, "Times New Roman", serif';
const SHARE_SANS = '-apple-system, system-ui, "Segoe UI", Roboto, sans-serif';
const SHARE_THEMES = {
    light: { back: '#f8fafc', text: '#1e293b', accent: '#0369a1', muted: '#64748b' },
    dark: { back: '#0f172a', text: '#e0f2fe', accent: '#38bdf8', muted: '#94a3b8' },
};

// `text` cut into lines no wider than maxWidth in the context's current font. Line breaks
// are kept, and a word too long for a line of its own is cut between characters.
function wrapLines(context, text, maxWidth) {
    const lines = [];
    const fits = (line) => context.measureText(line).width <= maxWidth;
    for (const paragraph of text.trim().split(/\n+/)) {
        let line = '';
        for (const word of paragraph.split(/\s+/).filter(Boolean)) {
            const longer = line ? `${line} ${word}` : word;
            if (fits(longer)) {
                line = longer;
                continue;
            }
            if (line) lines.push(line);
            line = '';
            for (const character of word) {
                if (line && !fits(line + character)) {
                    lines.push(line);
                    line = '';
                }
                line += character;
            }
        }
        lines.push(line);
    }
    return lines;
}

function drawShareImage({ text, title, author }, themeName) {
    const theme = SHARE_THEMES[themeName];
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    const width = SHARE_WIDTH - 2 * SHARE_MARGIN;

    // Each block is some lines in one style, with space above it.
    const block = (text, font, size, colour, lineHeight, space) => {
        context.font = `${font.replace('SIZE', `${size}px`)}`;
        return { font: context.font, colour, lineHeight: size * lineHeight, space,
                 lines: text ? wrapLines(context, text, width) : [] };
    };
    const heightOf = (blocks) => blocks.reduce(
        (sum, b) => sum + (b.lines.length ? b.space + b.lines.length * b.lineHeight : 0), 0);

    const credit = [
        block(title, `600 SIZE ${SHARE_SANS}`, 34, theme.accent, 1.35, 56),
        block(author, `SIZE ${SHARE_SANS}`, 30, theme.muted, 1.35, 8),
    ];
    let blocks;
    for (const size of SHARE_TEXT_SIZES) {
        blocks = [
            block('\u201c', `SIZE ${SHARE_SERIF}`, 160, theme.accent, 0.6, 0),
            block(text, `SIZE ${SHARE_SERIF}`, size, theme.text, 1.5, 0),
            ...credit,
        ];
        if (heightOf(blocks) + 2 * SHARE_MARGIN <= SHARE_WIDTH * 1.25) break;
    }

    canvas.width = SHARE_WIDTH;
    canvas.height = Math.ceil(Math.max(SHARE_WIDTH, heightOf(blocks) + 2 * SHARE_MARGIN));
    context.fillStyle = theme.back;
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.textBaseline = 'middle';

    let y = (canvas.height - heightOf(blocks)) / 2;
    for (const b of blocks) {
        if (!b.lines.length) continue;
        y += b.space;
        context.font = b.font;
        context.fillStyle = b.colour;
        for (const line of b.lines) {
            context.fillText(line, SHARE_MARGIN, y + b.lineHeight / 2);
            y += b.lineHeight;
        }
    }
    return canvas;
}

const shareDialog = document.getElementById('share-dialog');
if (shareDialog) {
    const preview = document.getElementById('share-preview');
    const send = document.getElementById('share-send');
    const save = document.getElementById('share-save');
    let file = null;
    let passage = null; // what the image is of: { text, title, author }

    const fail = () => alert('Could not make the image.');

    // Draws the passage in the chosen theme into the preview, then calls done.
    function render(done) {
        const theme = shareDialog.querySelector('input[name="share-theme"]:checked').value;
        drawShareImage(passage, theme).toBlob((blob) => {
            // A canvas too large for the browser gives no image.
            if (!blob) return fail();
            URL.revokeObjectURL(preview.src);
            preview.src = save.href = URL.createObjectURL(blob);
            preview.alt = passage.text;
            file = new File([blob], 'highlight.png', { type: 'image/png' });
            // The share sheet needs HTTPS and a browser that shares files; saving always works.
            send.classList.toggle('hidden', !navigator.canShare?.({ files: [file] }));
            done?.();
        }, 'image/png');
    }

    document.addEventListener('click', (event) => {
        const button = event.target.closest('.share-btn');
        if (!button) return;
        passage = cardPassage(button);
        // Starts in the page's theme each time; the choice is for this image only.
        const current = document.documentElement.dataset.theme
            || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
        shareDialog.querySelector(`input[name="share-theme"][value="${current}"]`).checked = true;
        render(() => shareDialog.showModal());
    });
    shareDialog.querySelectorAll('input[name="share-theme"]').forEach((input) => {
        input.addEventListener('change', () => render());
    });

    // Its own tap, with the image already made: iOS only opens the share sheet straight after one.
    send.addEventListener('click', () => {
        navigator.share({ files: [file] }).catch((error) => {
            // Closing the share sheet without sending is not a failure.
            if (error.name === 'AbortError') return;
            console.error('Share failed:', error);
            alert('Could not share the image. Try "save image" instead.');
        });
    });

    // A tap on the darkened page around the dialog closes it.
    shareDialog.addEventListener('click', (event) => {
        if (event.target !== shareDialog) return;
        const box = shareDialog.getBoundingClientRect();
        const inside = event.clientX >= box.left && event.clientX <= box.right
            && event.clientY >= box.top && event.clientY <= box.bottom;
        if (!inside) shareDialog.close();
    });
}

// Notes
////////
const noteDialog = document.getElementById('note-dialog');
if (noteDialog) {
    const form = document.getElementById('note-form');
    const field = form.elements.note;
    const save = document.getElementById('note-save');
    let opener = null; // the "add note" or "edit note" button of the card being written on

    document.addEventListener('click', (event) => {
        const button = event.target.closest('.note-btn');
        if (!button) return;
        opener = button;
        field.value = cardNote(button.closest('.highlight'));
        save.disabled = false;
        noteDialog.showModal();
    });

    // No closing on a tap outside, unlike the share preview: that would lose the writing.
    document.getElementById('note-cancel').addEventListener('click', () => noteDialog.close());

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        save.disabled = true;
        const button = opener;
        const body = new URLSearchParams({ note: field.value });
        fetch(`/note/${button.dataset.annotationId}`, { method: 'POST', headers: postHeaders(), body })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => {
                button.closest('.highlight').querySelector('[data-note]').innerHTML = data.html;
                button.querySelector('[data-label]').textContent = data.note ? 'edit note' : 'add note';
                noteDialog.close();
            })
            // The dialog stays open, so what was written isn't lost.
            .catch(error => {
                save.disabled = false;
                reportSaveFailure(error);
            });
    });
}

// One highlight at a time: focused view and review sessions
////////////////////////////////////////////////////////////
// Their links to the neighbouring highlights carry data-step, plus data-end where there is
// nothing further that way. Other pages have none, and ignore these keys and swipes.
if (document.querySelector('[data-step]')) {
  const step = (direction) => {
    const link = document.querySelector(`[data-step="${direction}"]:not([data-end])`);
    if (link) link.click();
  };

  const ARROWS = { ArrowLeft: 'prev', ArrowRight: 'next' };
  // What each letter presses. A review session has "read, next" instead of the card's button.
  const ACTIONS = { f: '.favorite-btn', r: '#read-next, .last-read-btn', a: '.archive-btn' };

  document.addEventListener('keydown', (event) => {
    // An open dialog has the keys: the page behind it stays put.
    if (dialogIsOpen()) return;
    // With a modifier the key is the browser's: ctrl+f finds, alt+left goes back.
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest('input, textarea, select')) return;
    if (ARROWS[event.key]) {
      event.preventDefault();
      step(ARROWS[event.key]);
      return;
    }
    const selector = ACTIONS[event.key.toLowerCase()];
    // Holding a key down must not toggle over and over.
    if (!selector || event.repeat) return;
    // "a" presses a button in the card's menu, which may not have been filled yet.
    const menu = document.querySelector('[data-card-menu]');
    if (menu) fillCardMenu(menu);
    document.querySelector(selector)?.click();
  });

  // The highlight follows the finger sideways, with an arrow showing where letting go leads.
  const SWIPE_PIXELS = 60;        // dragged this far, letting go moves on
  const DECIDE_PIXELS = 10;       // by here a touch is either a swipe or a scroll
  const HOLD_MILLISECONDS = 500;  // resting longer before moving is a long press or a text selection
  const EDGE_PIXELS = 30;         // touches from the edge are the phone's own back and forward
  const card = document.querySelector('.highlight'); // none on a finished session
  let touch = null;               // the touch being followed: where it began, and whether it is a swipe yet
  let arrow = null;               // on the page only during a swipe
  const SVG = 'http://www.w3.org/2000/svg';

  const showCard = (x) => {
    if (!card) return;
    // Sideways only, and only meanwhile: a moved card must not let the page be panned.
    card.closest('main').style.overflowX = x ? 'clip' : '';
    card.style.transform = x ? `translateX(${x}px)` : '';
  };

  const showArrow = (direction, distance) => {
    if (!arrow) {
      arrow = document.createElementNS(SVG, 'svg');
      arrow.id = 'swipe-arrow';
      arrow.setAttribute('aria-hidden', 'true');
      arrow.setAttribute('viewBox', '0 0 16 40');
      const line = document.createElementNS(SVG, 'path');
      line.setAttribute('stroke-width', '2.5');
      line.setAttribute('stroke-linecap', 'round');
      line.setAttribute('stroke-linejoin', 'round');
      arrow.append(line);
      document.body.append(arrow);
    }
    arrow.dataset.direction = direction;
    // Only a shade off the page, a step stronger once letting go would move on.
    arrow.setAttribute('class', 'fixed z-20 w-4 h-10 pointer-events-none fill-none stroke-current ' +
      'text-slate-300 data-[ready]:text-slate-400 dark:text-slate-700 dark:data-[ready]:text-slate-500 ' +
      (direction === 'next' ? 'right-3' : 'left-3'));
    arrow.firstChild.setAttribute('d', direction === 'next' ? 'M3 3 13 20 3 37' : 'M13 3 3 20 13 37');
    arrow.toggleAttribute('data-ready', distance >= SWIPE_PIXELS);
    arrow.style.opacity = Math.min(1, distance / SWIPE_PIXELS);
    // Beside the middle of what is on screen of the card.
    const box = card?.getBoundingClientRect();
    const middle = box ? (Math.max(box.top, 0) + Math.min(box.bottom, window.innerHeight)) / 2 : window.innerHeight / 2;
    arrow.style.top = `${middle - 20}px`;
  };

  const hideArrow = () => {
    arrow?.remove();
    arrow = null;
  };

  const settle = () => {
    touch = null;
    hideArrow();
    if (!card) return;
    // The card's own transition is for other things, and would make it trail the finger.
    card.style.transition = 'transform 150ms ease-out';
    showCard(0);
  };

  // A page still coasting from a flick can't be held; the swipe counts all the same.
  const holdScroll = (event) => {
    if (event.cancelable) event.preventDefault();
  };

  const linkTo = (direction) => document.querySelector(`[data-step="${direction}"]:not([data-end])`);

  document.addEventListener('touchstart', (event) => {
    if (touch) settle(); // a second finger calls it off
    const { clientX: x, clientY: y } = event.touches[0];
    const usable = event.touches.length === 1 && x > EDGE_PIXELS && x < window.innerWidth - EDGE_PIXELS
      && !event.target.closest('input, textarea, select, [role="listbox"]');
    if (usable) touch = { x, y, time: event.timeStamp, swiping: false };
  }, { passive: true });

  // Not passive: a swipe has to stop the page from scrolling under it.
  document.addEventListener('touchmove', (event) => {
    if (!touch) return;
    const x = event.touches[0].clientX - touch.x;
    const y = event.touches[0].clientY - touch.y;
    if (!touch.swiping) {
      // Zoomed in, a sideways drag pans the page; with text selected, it moves the selection.
      const busy = window.visualViewport?.scale > 1.01 || window.getSelection().toString() || dialogIsOpen();
      const sideways = Math.abs(x) > Math.abs(y);
      if (busy || event.timeStamp - touch.time > HOLD_MILLISECONDS) {
        touch = null;
        return;
      }
      // Held back from the first sideways movement, or the browser starts scrolling meanwhile.
      if (sideways) holdScroll(event);
      if (Math.hypot(x, y) < DECIDE_PIXELS) return;
      if (!sideways) {
        touch = null;
        return;
      }
      touch.swiping = true;
      if (card) card.style.transition = 'none';
    }
    holdScroll(event);
    const direction = x < 0 ? 'next' : 'prev';
    if (linkTo(direction)) {
      showCard(x);
      showArrow(direction, Math.abs(x));
    } else {
      showCard(x / 4); // nothing further that way
      hideArrow();
    }
  }, { passive: false });

  document.addEventListener('touchcancel', settle);
  document.addEventListener('touchend', (event) => {
    if (!touch) return;
    const x = event.changedTouches[0].clientX - touch.x;
    const direction = x < 0 ? 'next' : 'prev';
    if (!touch.swiping || Math.abs(x) < SWIPE_PIXELS || !linkTo(direction)) {
      settle();
      return;
    }
    touch = null;
    hideArrow();
    if (card) {
      // Off the screen while the next page loads.
      card.style.transition = 'transform 150ms ease-in, opacity 150ms';
      showCard(x < 0 ? -window.innerWidth : window.innerWidth);
      card.style.opacity = 0;
    }
    step(direction);
  });
  // "Back" can bring this page out of the browser's cache with the card still gone.
  window.addEventListener('pageshow', () => {
    if (card) card.style.opacity = '';
    settle();
  });
}

// Reading calendar (stats page)
////////////////////////////////
// A phone has no hover to show a day's title, so a tap (or pointing at it) writes it below.
const calendar = document.getElementById('reading-calendar');
if (calendar) {
  const readout = document.getElementById('calendar-readout');
  ['pointerover', 'click'].forEach((type) => calendar.addEventListener(type, (event) => {
    const day = event.target.closest('[data-day]');
    if (day) readout.textContent = day.title;
  }));
}

// Highlight navigation buttons
///////////////////////////////

// Get all highlight elements
const highlights = document.querySelectorAll('.highlight');
let currentHighlightIndex = -1;

// Focused view has no up/down buttons (see base.html) and shows one highlight per page, so it skips this section.
const prevHighlightBtn = document.getElementById('prevHighlight');
const nextHighlightBtn = document.getElementById('nextHighlight');
if (prevHighlightBtn && nextHighlightBtn) {
  prevHighlightBtn.addEventListener('click', () => navigateHighlights('prev'));
  nextHighlightBtn.addEventListener('click', () => navigateHighlights('next'));

  // On a long list, buttons to the very top and bottom. Either drops the outline, so that
  // the next arrow starts from an end of the list.
  if (highlights.length > 5) {
    const ends = { jumpTop: () => 0, jumpBottom: () => document.body.scrollHeight };
    Object.entries(ends).forEach(([id, position]) => {
      const button = document.getElementById(id);
      button.classList.remove('hidden');
      button.addEventListener('click', () => {
        highlights[currentHighlightIndex]?.classList.remove('highlight-current');
        currentHighlightIndex = -1;
        window.scrollTo({ top: position(), behavior: 'smooth' });
      });
    });
  }

  // Optional: Keyboard navigation
  document.addEventListener('keydown', (event) => {
    // With a modifier the key is the browser's: cmd+up jumps to the top of the page.
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    // In a form field the arrows move the cursor or the selection.
    if (event.target.closest('input, textarea, select') || dialogIsOpen()) return;
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      navigateHighlights('prev');
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      navigateHighlights('next');
    }
  });
}

function navigateHighlights(direction) {
  if (highlights.length === 0) return;

  // Remove outline from the previous highlight
  if (currentHighlightIndex >= 0) {
    highlights[currentHighlightIndex].classList.remove('highlight-current');
  }

  if (direction === 'next') {
    currentHighlightIndex = (currentHighlightIndex + 1) % highlights.length;
  } else {
    // With nothing outlined, up starts from the last.
    currentHighlightIndex = (Math.max(currentHighlightIndex, 0) - 1 + highlights.length) % highlights.length;
  }

  const currentHighlight = highlights[currentHighlightIndex];

  // Add outline to the current highlight
  currentHighlight.classList.add('highlight-current');

  // Scroll to the current highlight
  const rect = currentHighlight.getBoundingClientRect();
  const scrollTop = window.pageYOffset || document.documentElement.scrollTop;

  window.scrollTo({
    top: rect.top + scrollTop - 80, // padding from the top
    behavior: 'smooth'
  });
}

// Add CSS for highlight outline animation

// END Navigation between highlights
////////////////////////////////////

// Push notifications (digest page)
////////////////////////////////////
const pushPanel = document.getElementById('push-panel');
if (pushPanel) setUpPush(pushPanel);

function setUpPush(panel) {
  const status = document.getElementById('push-status');
  const enableBtn = document.getElementById('push-enable');
  const testBtn = document.getElementById('push-test');
  const disableBtn = document.getElementById('push-disable');

  function show(subscribed, message) {
    enableBtn.classList.toggle('hidden', subscribed);
    testBtn.classList.toggle('hidden', !subscribed);
    disableBtn.classList.toggle('hidden', !subscribed);
    status.textContent = message;
  }

  // On iOS these exist only in the home-screen app (iOS 16.4 or later).
  if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
    status.textContent = 'To get a daily notification on iPhone, add Capsule to your home screen and open it from there.';
    return;
  }

  async function post(url, body) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { ...postHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
  }

  async function currentSubscription() {
    const registration = await navigator.serviceWorker.getRegistration('/');
    return registration ? registration.pushManager.getSubscription() : null;
  }

  function keyBytes(base64url) {
    const base64 = base64url.replace(/-/g, '+').replace(/_/g, '/');
    return Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  }

  function sameKey(subscription, key) {
    const used = new Uint8Array(subscription.options.applicationServerKey || []);
    return used.length === key.length && used.every((byte, i) => byte === key[i]);
  }

  async function subscribe() {
    // Must be the first await: iOS only shows the prompt directly after a tap.
    if (await Notification.requestPermission() !== 'granted') {
      show(false, 'Notifications are blocked. Allow them in Settings, then try again.');
      return;
    }
    await navigator.serviceWorker.register('/sw.js');
    const registration = await navigator.serviceWorker.ready;
    const key = keyBytes(panel.dataset.publicKey);
    let subscription = await registration.pushManager.getSubscription();
    if (subscription && !sameKey(subscription, key)) {
      await subscription.unsubscribe();
      subscription = null;
    }
    subscription = subscription || await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: key,
    });
    await post('/push/subscribe', subscription.toJSON());
    show(true, 'Daily notifications are on for this device.');
  }

  function run(action) {
    action().catch(error => {
      console.error('Push setup failed:', error);
      status.textContent = 'That did not work. Reload the page and try again.';
    });
  }

  enableBtn.addEventListener('click', () => run(subscribe));

  testBtn.addEventListener('click', () => run(async () => {
    const subscription = await currentSubscription();
    if (!subscription) return show(false, 'This device is no longer subscribed.');
    status.textContent = 'Sending…';
    await post('/push/test', { endpoint: subscription.endpoint });
    status.textContent = 'Test notification sent.';
  }));

  disableBtn.addEventListener('click', () => run(async () => {
    const subscription = await currentSubscription();
    if (subscription) {
      await post('/push/unsubscribe', { endpoint: subscription.endpoint });
      await subscription.unsubscribe();
    }
    show(false, 'Daily notifications are off for this device.');
  }));

  run(async () => {
    const subscription = await currentSubscription();
    if (subscription && Notification.permission === 'granted'
        && sameKey(subscription, keyBytes(panel.dataset.publicKey))) {
      // Re-send it, in case the server lost its copy. That fails without a connection,
      // on the saved digest, and the notifications are on all the same.
      await post('/push/subscribe', subscription.toJSON())
        .catch(error => console.warn('Could not re-send the subscription:', error));
      show(true, 'Daily notifications are on for this device.');
    } else {
      show(false, 'Get a notification with your digest every day.');
    }
  });
}
