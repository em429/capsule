// Reads highlights from a Calibre library (never writes) and pairs its books with Readest's.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const query = (db, sql) => JSON.parse(execFileSync('sqlite3', ['-readonly', '-json', db, sql],
    { encoding: 'utf8', maxBuffer: 1 << 29 }) || '[]')

// Readwise's export writes formatting as Markdown, which no book contains.
export const plainText = markdown => markdown
    .replace(/!\[[^\]]*\]\([^)]*\)\s*/g, '')
    .replace(/\[\[[^\]]*\]\]\([^)]*\)/g, '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/(?<![\p{L}\p{N}\\])(\*{1,2}|_{1,2})(?=\S)(.+?)(?<=[^\s\\])\1(?![\p{L}\p{N}])/gu, '$2')
    .replace(/\\([*_[\]])/g, '$1')

export const readCalibre = library => {
    const db = join(library, 'metadata.db')
    const books = new Map()
    for (const row of query(db, `
        select a.book, a.format, a.user, a.annot_id, a.annot_data, b.title, b.path,
            (select group_concat(name, ' & ') from authors join books_authors_link l on l.author = authors.id
                where l.book = b.id) authors
        from annotations a join books b on b.id = a.book where a.annot_type = 'highlight'
        order by a.book, a.annot_id`)) {
        const data = JSON.parse(row.annot_data)
        const text = row.user === 'readwise' ? plainText(data.highlighted_text ?? '') : data.highlighted_text
        if (data.removed || !text?.trim()) continue
        if (!books.has(row.book)) books.set(row.book, {
            id: row.book, title: row.title, authors: row.authors ?? '', highlights: [],
            files: query(db, `select name, format from data where book = ${Number(row.book)}`)
                .map(f => ({ format: f.format, path: join(library, row.path, `${f.name}.${f.format.toLowerCase()}`) })),
        })
        books.get(row.book).highlights.push({
            key: `calibre:${row.book}:${row.annot_id}`, format: row.format,
            text, notes: data.notes ?? '', style: data.style,
            created: Date.parse(data.timestamp) || 0,
            spine: data.spine_index, spineName: data.spine_name,
            startCfi: data.start_cfi, endCfi: data.end_cfi,
        })
    }
    // Positioned highlights go first, so an imported copy of one is the duplicate.
    for (const book of books.values())
        book.highlights.sort((a, b) => !a.startCfi - !b.startCfi)
    return [...books.values()]
}

/** KOReader's partial MD5, which is how Readest names a book file. */
export const partialMD5 = bytes => {
    const hash = createHash('md5')
    for (let i = -1; i <= 10; i++) {
        const start = i < 0 ? 0 : 1024 * 4 ** i
        if (start >= bytes.length) break
        hash.update(bytes.subarray(start, start + 1024))
    }
    return hash.digest('hex')
}

export const titleKey = title => (title ?? '').split(/[:(]/)[0].normalize('NFKD').toLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, '')

const PREFERRED = ['EPUB', 'AZW3', 'MOBI', 'PDF']

/** Gives each book its `target` in Readest, if it has one there. */
export const matchBooks = (books, readest) => {
    const live = readest.filter(r => !r.deleted_at && PREFERRED.includes(r.format))
    return books.map(book => {
        const hashes = new Set(book.files.filter(f => existsSync(f.path))
            .map(f => partialMD5(readFileSync(f.path))))
        const target = live.find(r => hashes.has(r.book_hash))
            ?? live.filter(r => titleKey(book.title) && titleKey(r.title) === titleKey(book.title))
                .sort((a, b) => PREFERRED.indexOf(a.format) - PREFERRED.indexOf(b.format))[0]
        return { ...book, target }
    })
}
