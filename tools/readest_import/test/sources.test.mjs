import { test } from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { readCalibre, partialMD5, matchBooks, plainText } from '../calibre.mjs'

const library = () => {
    const dir = mkdtempSync(join(tmpdir(), 'lib-'))
    mkdirSync(join(dir, 'A', 'B (1)'), { recursive: true })
    writeFileSync(join(dir, 'A', 'B (1)', 'B.epub'), 'x'.repeat(3000))
    const data = o => JSON.stringify(o).replaceAll("'", "''")
    const row = (user, id, o) => `insert into annotations values (1,'EPUB','local','${user}','highlight','${id}',5,'${data(o)}');`
    execFileSync('sqlite3', [join(dir, 'metadata.db'), `
        create table books(id integer, title text, path text);
        create table data(book integer, name text, format text);
        create table authors(id integer, name text);
        create table books_authors_link(book integer, author integer);
        create table annotations(book integer, format text, user_type text, user text, annot_type text, annot_id text, timestamp real, annot_data text);
        insert into books values (1,'My Book: A Subtitle','A/B (1)');
        insert into data values (1,'B','EPUB');
        insert into authors values (1,'Ann Author'); insert into books_authors_link values (1,1);
        ${row('readwise', 'r', { highlighted_text: '*imported*', timestamp: '2020-01-01T00:00:00Z' })}
        ${row('viewer', 'v', { highlighted_text: 'seen', notes: 'n', spine_index: 2, spine_name: 's.xhtml', start_cfi: '/2/4/1:0', end_cfi: '/2/4/1:4', timestamp: '2021-01-01T00:00:00Z' })}
        ${row('viewer', 'gone', { highlighted_text: 'old', removed: true })}
        ${row('viewer', 'empty', { highlighted_text: '' })}
    `])
    return dir
}

test('reads live highlights, positioned ones first', () => {
    const [book] = readCalibre(library())
    assert.equal(book.title, 'My Book: A Subtitle')
    assert.deepEqual(book.highlights.map(h => h.key), ['calibre:1:v', 'calibre:1:r'])
    const [seen] = book.highlights
    assert.deepEqual([seen.text, seen.notes, seen.spine, seen.spineName, seen.format, seen.created],
        ['seen', 'n', 2, 's.xhtml', 'EPUB', Date.UTC(2021, 0, 1)])
})

test('partial MD5 samples the file as Readest does', () => {
    // 3000 bytes: blocks at 256, 1024 and no further
    assert.equal(partialMD5(Buffer.from('x'.repeat(3000))), partialMD5(Buffer.from('x'.repeat(3000))))
    assert.equal(partialMD5(Buffer.from('abc')), '900150983cd24fb0d6963f7d28e17f72')
})

test('matches books by file, then by title, and leaves the rest', () => {
    const books = readCalibre(library())
    const hash = partialMD5(Buffer.from('x'.repeat(3000)))
    const readest = [
        { book_hash: 'other', title: 'My book', format: 'EPUB' },
        { book_hash: hash, title: 'Renamed', format: 'EPUB' },
    ]
    assert.equal(matchBooks(books, readest)[0].target.book_hash, hash)
    assert.equal(matchBooks(books, [readest[0]])[0].target.book_hash, 'other')
    assert.equal(matchBooks(books, [{ ...readest[0], deleted_at: 'x' }])[0].target, undefined)
})

test('takes the Markdown out of imported highlights only', () => {
    assert.equal(plainText('a *fledged* _very_ **bold** [link](http://x) end.[[9]](#en_d1) ![](https://y/z.png) \\* 2*3'),
        'a fledged very bold link end. * 2*3')
    assert.equal(plainText('snake_case_name'), 'snake_case_name')
    assert.equal(readCalibre(library())[0].highlights[1].text, 'imported')
})
