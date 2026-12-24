#!/usr/bin/env node
// Copies Calibre highlights onto the same books in a Readest account. See README.md.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'
import { readCalibre, matchBooks, partialMD5 } from './calibre.mjs'
import { openBook } from './books.mjs'
import { locate } from './locate.mjs'
import { readestClient } from './readest.mjs'

/** The book as Readest has it, from the library or else from Readest itself. */
const bookFile = async (book, client, work) => {
    const { book_hash: hash, format } = book.target
    const own = book.files.find(f => existsSync(f.path) && partialMD5(readFileSync(f.path)) === hash)
    if (own) return readFileSync(own.path)
    const cached = join(work, `${hash}.${format.toLowerCase()}`)
    if (!existsSync(cached)) writeFileSync(cached, await client.download(book.target))
    return readFileSync(cached)
}

// Calibre's positions only mean something in the format they were made in.
const positioned = book => book.highlights.map(h =>
    h.format === 'EPUB' && book.target.format === 'EPUB' ? h : { ...h, startCfi: undefined })

export const run = async ({ library, work, only, send, undo, log = console.log }, client) => {
    mkdirSync(work, { recursive: true, mode: 0o700 })
    const sentFile = join(work, 'sent.json')
    const sent = existsSync(sentFile) ? JSON.parse(readFileSync(sentFile, 'utf8')) : {}
    const wanted = (id, title) => !only || `${id}` === only || title.toLowerCase().includes(only.toLowerCase())

    if (undo) {
        for (const [hash, { book, title, id, notes }] of Object.entries(sent)) {
            if (!wanted(id, title)) continue
            await client.remove(book, notes)
            delete sent[hash]
            writeFileSync(sentFile, JSON.stringify(sent))
            log(`${title}: removed ${notes.length}`)
        }
        return
    }

    const report = []
    const say = line => { report.push(line); log(line) }
    const details = []
    const totals = {}
    const count = (what, n = 1) => { totals[what] = (totals[what] ?? 0) + n }

    const books = matchBooks(readCalibre(library).filter(b => wanted(b.id, b.title)), await client.books())
    // several Calibre books may be one Readest book
    const targets = new Map()
    for (const book of books.filter(b => b.target)) {
        const known = targets.get(book.target.book_hash)
        if (!known) targets.set(book.target.book_hash, book)
        else targets.set(book.target.book_hash, {
            ...known, files: [...known.files, ...book.files], highlights: [...known.highlights, ...book.highlights],
        })
    }

    for (const book of targets.values()) {
        const highlights = positioned(book)
        let found
        try {
            const opened = await openBook(await bookFile(book, client, work), book.target.format)
            found = await locate(opened, highlights)
        } catch (error) {
            say(`${book.title}: skipped, ${error.message}`)
            count('in books that would not open', highlights.length)
            continue
        }
        const tally = {}
        found.results.forEach((r, i) => {
            const what = r.status === 'found' ? r.tier : r.status
            tally[what] = (tally[what] ?? 0) + 1
            count(what)
            if (r.ambiguous) count('ambiguous')
            if (r.status === 'not found' || ['ends', 'pieces', 'partly'].includes(r.tier) || r.ambiguous)
                details.push(`[${r.ambiguous ? 'one of several places' : what}] ${book.title}: ${highlights[i].text.replace(/\s+/g, ' ')}`)
        })
        const placed = highlights.length - (tally['not found'] ?? 0)
        say(`${book.title}: ${placed} of ${highlights.length} (${book.target.format}; ${Object.entries(tally).map(([k, n]) => `${k} ${n}`).join(', ')})`)

        if (send && found.notes.length) {
            const { book_hash, meta_hash } = book.target
            // logged before sending, so a send cut off half way can still be undone
            sent[book_hash] = { book: { book_hash, meta_hash }, id: book.id, title: book.title, notes: found.notes }
            writeFileSync(sentFile, JSON.stringify(sent))
            await client.push(book.target, found.notes)
        }
    }

    const absent = books.filter(b => !b.target)
    if (absent.length) say(`\nNot in Readest, left alone (${absent.length} books):\n`
        + absent.map(b => `  ${b.title} (${b.highlights.length})`).join('\n'))
    say(`\n${send ? 'Sent' : 'Dry run, nothing sent'}. ${Object.entries(totals).map(([k, n]) => `${k}: ${n}`).join(', ')}`)
    writeFileSync(join(work, 'report.txt'), [...report, '', 'To check by hand:', ...details].join('\n'))
}

const main = async () => {
    const { values } = parseArgs({ options: {
        library: { type: 'string' }, work: { type: 'string' }, only: { type: 'string' },
        'token-file': { type: 'string' }, send: { type: 'boolean' }, undo: { type: 'boolean' },
    } })
    const token = (values['token-file'] ? readFileSync(values['token-file'], 'utf8') : process.env.READEST_TOKEN ?? '')
        .trim().replace(/^"|"$/g, '')
    if (!token) throw new Error('Set READEST_TOKEN (see README.md).')
    const library = values.library ?? dirname(execFileSync('git',
        ['config', '--path', 'capsule.calibredb'], { encoding: 'utf8' }).trim())
    console.warn = () => {} // foliate-js remarks on every imperfect chapter
    await run({ ...values, library, work: values.work ?? join(homedir(), '.cache', 'readest-import') },
        readestClient(token))
}

if (process.argv[1] === fileURLToPath(import.meta.url))
    await main().catch(error => { console.error(error.message); process.exit(1) })
