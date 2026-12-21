// Every POST must send the per-session CSRF token from the <meta> tag in base.html.
function postHeaders() {
    return { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content };
}

// Shown when a save fails, so the user knows the change did not stick.
function reportSaveFailure(error) {
    console.error('Save failed:', error);
    alert('Could not save that change. Reload the page and try again.');
}

// Favorite and last read toggle event listeners
document.addEventListener('click', function(e) {
    if (e.target.closest('.favorite-btn')) {
        const btn = e.target.closest('.favorite-btn');
        const annotationId = btn.dataset.annotationId;
        const isFavorite = btn.dataset.isFavorite === 'true';

        if (confirm("Are you sure you want to " + (isFavorite ? "unfavorite" : "favorite") + " this annotation?")) {
            fetch(`/toggle_favorite/${annotationId}`, { method: 'POST', headers: postHeaders() })
                .then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    return response.json();
                })
                .then(data => {
                    // Use the stored state from the server, not the state this page had when it loaded.
                    btn.dataset.isFavorite = data.is_favorite ? 'true' : 'false';
                    btn.querySelector('svg').style.fill = data.is_favorite ? 'currentColor' : 'none';
                })
                .catch(reportSaveFailure);
        }
    }

    if (e.target.closest('.last-read-btn')) {
        const btn = e.target.closest('.last-read-btn');
        const annotationId = btn.dataset.annotationId;

        fetch(`/update_last_read/${annotationId}`, { method: 'POST', headers: postHeaders() })
            .then(response => {
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                return response.json();
            })
            .then(data => {
                // `display` is formatted by the server with the same helper as the page, so the time zone matches.
                btn.querySelector('.last-read').textContent = data.display;
            })
            .catch(reportSaveFailure);
    }
});

function toggleChapterName(element) {
    const chapterName = element.previousElementSibling;
    chapterName.classList.toggle('hidden');
}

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

    applyFiltersButton.addEventListener('click', function() {
        const readFilter = document.querySelector('input[name="read_filter"]:checked').value;
        const favoriteFilter = document.querySelector('input[name="favorite_filter"]:checked').value;

        applyFilters(readFilter, favoriteFilter);
    });

    // Close the dropdown when clicking outside of it
    document.addEventListener('click', function(event) {
        if (!filterButton.contains(event.target) && !filterMenu.contains(event.target)) {
            filterMenu.classList.add('hidden');
        }
    });
});

function applyFilters(readFilter, favoriteFilter) {
    const params = new URLSearchParams();
    params.append('read_filter', readFilter);
    params.append('favorite_filter', favoriteFilter);

    fetch('/apply_filters', { method: 'POST', headers: postHeaders(), body: params })
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            location.reload();
        })
        .catch(reportSaveFailure);
}








// Books page search
////////////////////
// Filters the book list as you type. Only #books-list is touched, so the flashback and recently annotated sections are unaffected.
const booksSearch = document.getElementById('books-search');
if (booksSearch) {
  booksSearch.addEventListener('input', () => {
    const query = booksSearch.value.trim().toLowerCase();
    let shown = 0;
    document.querySelectorAll('#books-list li').forEach(item => {
      const match = item.dataset.title.includes(query);
      item.classList.toggle('hidden', !match);
      if (match) shown++;
    });
    document.getElementById('books-no-match').classList.toggle('hidden', shown > 0);
  });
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

  // Optional: Keyboard navigation
  document.addEventListener('keydown', (event) => {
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
    currentHighlightIndex = (currentHighlightIndex - 1 + highlights.length) % highlights.length;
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
const style = document.createElement('style');
style.textContent = `
  @keyframes fadeOutline {
    0% { outline-color: rgba(99, 102, 241, 0); }
    50% { outline-color: rgba(99, 102, 241, 1); }
    100% { outline-color: rgba(99, 102, 241, 0.3); }
  }
  .highlight-current {
    outline: 2px solid rgba(99, 102, 241, 0.3);
    outline-offset: 0px;
    //outline-style: dashed;
    animation: fadeOutline 1s ease-in-out;
    background-color: rgba(99, 102, 241, 0.1);
  }
`;
document.head.appendChild(style);

// END Navigation between highlights
////////////////////////////////////
