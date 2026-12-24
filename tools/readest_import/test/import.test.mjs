import { test } from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { run } from '../import.mjs'
import { partialMD5 } from '../calibre.mjs'
import { makeEpub } from './helpers.mjs'

const setup = () => {
    const library = mkdtempSync(join(tmpdir(), 'lib-'))
    mkdirSync(join(library, 'b'))
    const file = makeEpub(['<p>Hello there, world.</p>'])
    writeFileSync(join(library, 'b', 'B.epub'), file)
    const data = JSON.stringify({ highlighted_text: 'Hello there', timestamp: '2021-01-01T00:00:00Z' })
    execFileSync('sqlite3', [join(library, 'metadata.db'), `
        create table books(id integer, title text, path text);
        create table data(book integer, name text, format text);
        create table authors(id integer, name text);
        create table books_authors_link(book integer, author integer);
        create table annotations(book integer, format text, user text, annot_type text, annot_id text, annot_data text);
        insert into books values (1,'Here','b'), (2,'Absent','b');
        insert into data values (1,'B','EPUB');
        insert into annotations values (1,'EPUB','viewer','highlight','a','${data}'), (2,'EPUB','viewer','highlight','z','${data}');`])
    const sent = []
    const client = {
        books: async () => [{ book_hash: partialMD5(file), meta_hash: 'm', title: 'Here', format: 'EPUB' }],
        download: async () => Buffer.from(file),
        push: async (book, notes) => sent.push(...notes),
        remove: async (book, notes) => sent.push(...notes.map(n => ({ ...n, deleted: true }))),
    }
    const lines = []
    const options = { library, work: mkdtempSync(join(tmpdir(), 'work-')), log: l => lines.push(l) }
    return { client, sent, lines, options }
}

test('a dry run sends nothing and says what it would do', async () => {
    const { client, sent, lines, options } = setup()
    await run(options, client)
    assert.equal(sent.length, 0)
    assert.match(lines.join('\n'), /Here: 1 of 1/)
    assert.match(lines.join('\n'), /Not in Readest[^\n]*\n\s+Absent \(1\)/)
    assert.match(readFileSync(join(options.work, 'report.txt'), 'utf8'), /Here: 1 of 1/)
})

test('sends with --send, and --undo takes back what was sent', async () => {
    const { client, sent, options } = setup()
    await run({ ...options, send: true }, client)
    assert.equal(sent.length, 1)
    await run({ ...options, undo: true }, client)
    assert.equal(sent[1].deleted, true)
    assert.equal(sent[1].id, sent[0].id)
})

test('--only limits the run to matching books', async () => {
    const { client, sent, options } = setup()
    await run({ ...options, send: true, only: 'nothing like it' }, client)
    assert.equal(sent.length, 0)
})
