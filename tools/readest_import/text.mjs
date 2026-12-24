// Finds a highlight's text in a book, however the two differ in layout.

const DROPPED = /[\s\u00ad\u200b-\u200d\ufeff\p{Pd}\p{M}]/gu
const QUOTES = [[/[‘’‚‛′]/g, "'"], [/[“”„‟«»″]/g, '"']]
const LETTER = /\p{L}/u
const WORDY = /[\p{L}\p{N}]/u

const folds = new Map()
const fold = char => {
    if (!folds.has(char)) folds.set(char, foldOne(char))
    return folds.get(char)
}
const foldOne = char => {
    let s = char.normalize('NFKD').replace(DROPPED, '').toLowerCase()
    for (const [from, to] of QUOTES) s = s.replace(from, to)
    return s
}

const textNodes = doc => {
    const nodes = []
    const walker = doc.createTreeWalker(doc.body ?? doc.documentElement, 4 /* SHOW_TEXT */)
    for (let node; (node = walker.nextNode());) {
        const parent = node.parentNode.localName.toLowerCase()
        if (parent !== 'script' && parent !== 'style') nodes.push(node)
    }
    return nodes
}

const lettersOf = exact => {
    let letters = ''
    const at = []
    for (let i = 0; i < exact.length; i++) if (LETTER.test(exact[i])) {
        letters += exact[i]
        at.push(i)
    }
    return { letters, at }
}

export const indexSection = doc => {
    let exact = ''
    const spots = [] // for each character of `exact`: [node, start, end]
    for (const node of textNodes(doc)) {
        let offset = 0
        for (const char of node.nodeValue) {
            for (const folded of fold(char)) {
                // one spot per UTF-16 unit, as string searching counts them
                for (let k = 0; k < folded.length; k++) spots.push([node, offset, offset + char.length])
                exact += folded
            }
            offset += char.length
        }
    }
    return { doc, exact, spots, ...lettersOf(exact) }
}

/** Where a DOM position falls in a section's folded text. */
export const positionOf = (section, node, offset) => {
    // Comparing DOM points is slow in jsdom, so it is left for the rare element position.
    if (node.nodeType !== 3) {
        const range = section.doc.createRange()
        range.setStart(node, offset)
        const walker = section.doc.createTreeWalker(section.doc.body, 4)
        for (let text; (text = walker.nextNode());) if (range.comparePoint(text, 0) >= 0) {
            node = text
            offset = 0
            break
        }
    }
    const i = section.spots.findIndex(([n, , end]) => n === node && end > offset)
    return i < 0 ? section.exact.length : i
}

const allIndexes = (haystack, needle) => {
    const found = []
    for (let i = haystack.indexOf(needle); i >= 0; i = haystack.indexOf(needle, i + 1)) found.push(i)
    return found
}

const foldAll = text => Array.from(text, fold).join('')

// Each tier gives [start, end) pairs as positions in `exact`.
const tiers = target => {
    const { letters } = lettersOf(target)
    const lead = target.length - target.replace(/^[^\p{L}\p{N}]+/u, '').length
    const trail = target.length - target.replace(/[^\p{L}\p{N}]+$/u, '').length
    // the punctuation around the letters, which a letters-only match leaves out
    const widen = (exact, start, end) => {
        for (let n = 0; n < lead && start > 0 && !WORDY.test(exact[start - 1]); n++) start--
        for (let n = 0; n < trail && end < exact.length && !WORDY.test(exact[end]); n++) end++
        return [start, end]
    }
    const list = [['exact', s => allIndexes(s.exact, target).map(i => [i, i + target.length])]]
    if (letters.length >= 12) list.push(['letters', s => allIndexes(s.letters, letters)
        .map(i => widen(s.exact, s.at[i], s.at[i + letters.length - 1] + 1))])
    if (letters.length >= 60) list.push(['ends', s => {
        const head = letters.slice(0, 30), tail = letters.slice(-30)
        return allIndexes(s.letters, head).flatMap(i => {
            const j = s.letters.indexOf(tail, i + 30)
            return j < 0 || j + 30 - i > letters.length * 1.5 ? []
                : [widen(s.exact, s.at[i], s.at[j + 29] + 1)]
        })
    }])
    return list
}

const rangeOf = (section, start, end) => {
    const range = section.doc.createRange()
    const [first, from] = section.spots[start]
    const [last, , to] = section.spots[end - 1]
    range.setStart(first, from)
    range.setEnd(last, to)
    return range
}

const pairs = new WeakMap()
const joined = (a, b) => {
    if (!pairs.has(a)) pairs.set(a, join(a, b))
    return pairs.get(a)
}
const join = (a, b) => {
    const exact = a.exact + b.exact
    return { exact, ...lettersOf(exact) }
}

const distance = (hint, section, start) => !hint ? 0
    : Math.abs(section - hint.section) * 1e9 + Math.abs(start - (hint.offset ?? 0))

const findWhole = (sections, text, hint) => {
    const target = foldAll(text)
    if (!target) return null
    for (const [tier, search] of tiers(target)) {
        const hits = sections.flatMap((s, section) =>
            search(s).map(([start, end]) => ({ section, start, end })))
        if (!hits.length) for (let i = 0; i + 1 < sections.length; i++) {
            const a = sections[i], cut = a.exact.length
            for (const [start, end] of search(joined(a, sections[i + 1])))
                if (start < cut && end > cut) hits.push({ section: i, start, end, cut })
        }
        if (!hits.length) continue
        hits.sort((a, b) => distance(hint, a.section, a.start) - distance(hint, b.section, b.start))
        const { section, start, end, cut } = hits[0]
        const ranges = cut === undefined
            ? [{ section, start, end, range: rangeOf(sections[section], start, end) }]
            : [{ section, start, end: cut, range: rangeOf(sections[section], start, cut) },
                { section: section + 1, start: 0, end: end - cut, range: rangeOf(sections[section + 1], 0, end - cut) }]
        return { tier, occurrences: hits.length, ranges }
    }
    return null
}

// line breaks, a free-standing ellipsis, the space after a sentence
const BREAKS = /\n+|(?<=^|\s)\[?(?:\.\s?\.\s?\.|…)\]?(?=\s|$)|(?<=[.!?]["”’)\]]?)\s+/u
const letterCount = text => lettersOf(foldAll(text)).letters.length

// A passage cut together from parts, or with something in the middle of it in
// this edition: look for its sentences one by one.
const findPieces = (sections, text, hint) => {
    const pieces = text.split(BREAKS).filter(p => p && letterCount(p) >= 20)
    if (pieces.length < 2) return null
    const ranges = []
    let found = 0, last
    for (const piece of pieces) {
        const hit = findWhole(sections, piece, last ?? hint)
        if (!hit) continue
        found += letterCount(piece)
        for (const next of hit.ranges) {
            const previous = ranges.at(-1)
            if (previous?.section === next.section && next.start >= previous.start && next.start - previous.end <= 5) {
                previous.end = Math.max(previous.end, next.end)
                previous.range.setEnd(next.range.endContainer, next.range.endOffset)
            } else ranges.push({ ...next })
        }
        last = { section: ranges.at(-1).section, offset: ranges.at(-1).end }
    }
    const share = found / letterCount(text)
    if (share < 0.5) return null
    const missing = pieces.some(p => !findWhole(sections, p))
    return { tier: missing ? 'partly' : 'pieces', occurrences: 1, ranges }
}

/**
 * @returns {{ tier, occurrences, ranges: {section, start, end, range}[] } | null}
 * with several ranges when the passage is in separate parts.
 */
export const findText = (sections, text, hint) =>
    findWhole(sections, text, hint) ?? findPieces(sections, text, hint)
