import { test } from 'node:test'
import assert from 'node:assert/strict'
import { openBook } from '../books.mjs'
import { locate, colorOf } from '../locate.mjs'
import { makeEpub } from './helpers.mjs'

const book = () => openBook(makeEpub(['<p>Red fish, blue fish.</p>', '<p>One</p><p>Red fish again</p>']), 'EPUB')
const highlight = over => ({ key: 'calibre:1:u', text: 'Red fish', notes: '', created: 1000, ...over })

test('uses Calibre\'s position to choose between two copies', async () => {
    const { notes } = await locate(await book(), [highlight({
        spine: 1, startCfi: '/2/4/4/1:0', endCfi: '/2/4/4/1:8', notes: 'mine', style: { kind: 'color', which: 'purple' },
    })])
    assert.equal(notes.length, 1)
    assert.equal(notes[0].cfi, 'epubcfi(/6/4!/4/4,/1:0,/1:8)')
    assert.deepEqual(
        { ...notes[0], id: undefined, cfi: undefined },
        { id: undefined, cfi: undefined, type: 'annotation', text: 'Red fish', note: 'mine', style: 'highlight', color: 'violet', createdAt: 1000, updatedAt: 1000 })
})

test('ids stay the same from run to run', async () => {
    const a = await locate(await book(), [highlight()])
    const b = await locate(await book(), [highlight()])
    assert.equal(a.notes[0].id, b.notes[0].id)
})

test('reports what it cannot find', async () => {
    const { notes, results } = await locate(await book(), [highlight({ text: 'green eggs' })])
    assert.equal(notes.length, 0)
    assert.equal(results[0].status, 'not found')
})

test('drops a highlight lying over one already placed', async () => {
    const { notes, results } = await locate(await book(), [
        highlight({ spine: 0, startCfi: '/2/4/2/1:0', endCfi: '/2/4/2/1:8' }),
        highlight({ key: 'calibre:1:r', text: 'Red fish, blue', spine: 0, startCfi: '/2/4/2/1:0', endCfi: '/2/4/2/1:14' }),
    ])
    assert.equal(notes.length, 1)
    assert.equal(results[1].status, 'duplicate')
})

test('turns Calibre styles into Readest ones', () => {
    assert.deepEqual(colorOf({ kind: 'color', which: 'yellow' }), { style: 'highlight', color: 'yellow' })
    assert.deepEqual(colorOf({ kind: 'decoration', which: 'wavy' }), { style: 'squiggly', color: 'red' })
    assert.deepEqual(colorOf({ kind: 'decoration', which: 'strikeout' }), { style: 'underline', color: 'red' })
    assert.deepEqual(colorOf(undefined), { style: 'highlight', color: 'yellow' })
})
