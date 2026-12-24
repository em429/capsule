// Turns Calibre highlights into Readest annotations for one book.
import { createHash } from 'node:crypto'
import * as CFI from 'foliate-js/epubcfi.js'
import { indexSection, positionOf, findText } from './text.mjs'

const COLORS = { yellow: 'yellow', blue: 'blue', red: 'red', green: 'green', purple: 'violet', pink: 'violet' }

export const colorOf = style => style?.kind === 'decoration'
    ? { style: style.which === 'wavy' ? 'squiggly' : 'underline', color: 'red' }
    : { style: 'highlight', color: COLORS[style?.which] ?? 'yellow' }

/** The same highlight gets the same id on every run. */
export const noteId = (key, part) =>
    createHash('md5').update(`${key}:${part}`).digest('hex').slice(0, 12)

// Calibre counts from the document, a standard CFI from its root element.
const hintFor = (sections, book, h) => {
    const byName = book.sections.findIndex(s => s.href && h.spineName && s.href.endsWith(h.spineName))
    const section = byName >= 0 ? byName : h.spine
    if (section === undefined || !sections[section]) return
    try {
        const range = CFI.toRange(sections[section].doc, CFI.parse(`epubcfi(${h.startCfi.slice(2)})`))
        return { section, offset: positionOf(sections[section], range.startContainer, range.startOffset) }
    } catch {
        return { section }
    }
}

const covers = (a, b) => a.section === b.section
    && Math.min(a.end, b.end) - Math.max(a.start, b.start) >= 0.8 * Math.min(a.end - a.start, b.end - b.start)

/**
 * @returns notes to send, and for each highlight, in order, what became of it.
 */
export const locate = async (book, highlights) => {
    const sections = []
    for (const section of book.sections) sections.push(indexSection(await section.load()))

    const notes = [], placed = [], results = []
    for (const h of highlights) {
        const hint = h.startCfi ? hintFor(sections, book, h) : undefined
        const hit = findText(sections, h.text, hint)
        if (!hit) {
            results.push({ status: 'not found' })
            continue
        }
        const twin = placed.find(p => hit.ranges.every(r => p.ranges.some(q => covers(r, q))))
        if (twin) {
            if (!twin.note.note) twin.note.note = h.notes
            results.push({ status: 'duplicate' })
            continue
        }
        const added = hit.ranges.map(({ section, range }, part) => ({
            id: noteId(h.key, part),
            type: 'annotation',
            cfi: CFI.joinIndir(book.sections[section].cfi, CFI.fromRange(range)),
            text: hit.ranges.length === 1 ? h.text : range.toString(),
            note: part === 0 ? h.notes : '',
            ...colorOf(h.style),
            createdAt: h.created,
            updatedAt: h.created,
        }))
        notes.push(...added)
        placed.push({ ranges: hit.ranges, note: added[0] })
        results.push({ status: 'found', tier: hit.tier, ambiguous: hit.occurrences > 1 && !hint })
    }
    return { notes, results }
}
