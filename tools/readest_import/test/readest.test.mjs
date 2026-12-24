import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readestClient } from '../readest.mjs'

const fakeFetch = (replies, calls = []) => async (url, options = {}) => {
    calls.push({ url: String(url), ...options })
    const body = replies.shift() ?? {}
    return { ok: !body.error, status: body.error ? 403 : 200, json: async () => body, arrayBuffer: async () => new ArrayBuffer(3) }
}
const note = { id: 'a', cfi: 'epubcfi(/6/2)', createdAt: 1, updatedAt: 1 }

test('sends notes under their book, in batches, with the token', async () => {
    const calls = []
    const client = readestClient('tok', fakeFetch([], calls))
    await client.push({ book_hash: 'h', meta_hash: 'm' }, Array.from({ length: 150 }, (_, i) => ({ ...note, id: `${i}` })))
    assert.equal(calls.length, 2)
    assert.equal(calls[0].headers.Authorization, 'Bearer tok')
    const sent = JSON.parse(calls[0].body).notes
    assert.equal(sent.length, 100)
    assert.deepEqual([sent[0].bookHash, sent[0].metaHash], ['h', 'm'])
})

test('removes by marking deleted now', async () => {
    const calls = []
    await readestClient('tok', fakeFetch([], calls)).remove({ book_hash: 'h' }, [note])
    const [sent] = JSON.parse(calls[0].body).notes
    assert.ok(sent.deletedAt > 1 && sent.updatedAt === sent.deletedAt)
})

test('stops with the server\'s reason', async () => {
    const client = readestClient('tok', fakeFetch([{ error: 'Not authenticated' }]))
    await assert.rejects(client.books(), /403.*Not authenticated/)
})

test('downloads a book by the key its listing gives', async () => {
    const calls = []
    const client = readestClient('tok', fakeFetch([
        { files: [{ file_key: 'u/h/cover.png' }, { file_key: 'u/h/h.epub' }] },
        { downloadUrl: 'https://files.example/h' },
    ], calls))
    assert.equal((await client.download({ book_hash: 'h', format: 'EPUB' })).length, 3)
    assert.match(calls[1].url, /download\?fileKey=u%2Fh%2Fh\.epub/)
    assert.equal(calls[2].headers, undefined)
})
