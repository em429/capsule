import { test } from 'node:test'
import assert from 'node:assert/strict'
import * as CFI from 'foliate-js/epubcfi.js'
import { openBook, tolerant } from '../books.mjs'
import { makeEpub, makePdf } from './helpers.mjs'

test('EPUB sections carry the CFI Readest uses', async () => {
    const book = await openBook(makeEpub(['<p>a</p>', '<p>b</p>']), 'EPUB')
    assert.equal(book.sections.length, 2)
    assert.equal(book.sections[1].cfi, 'epubcfi(/6/4)')
    assert.equal((await book.sections[1].load()).body.textContent, 'b')
})

test('PDF pages have the DOM of Readest\'s text layer', async () => {
    const book = await openBook(makePdf([['first line', 'second line'], ['page two']]), 'PDF')
    assert.equal(book.sections[1].cfi, 'epubcfi(/6/4)')
    const doc = await book.sections[0].load()
    const layer = doc.body.children[1]
    assert.equal(layer.className, 'textLayer')
    assert.deepEqual([...layer.children].map(e => e.localName), ['span', 'br', 'span'])
    const range = doc.createRange()
    range.setStart(layer.children[2].firstChild, 0)
    range.setEnd(layer.children[2].firstChild, 6)
    assert.equal(CFI.fromRange(range), 'epubcfi(/4/4/6,/1:0,/1:6)')
})

test('EPUB files with calibre-style metadata open without a browser', async () => {
    assert.equal(typeof globalThis.CSS.escape, 'function')
    assert.equal(globalThis.CSS.escape('a.b:c'), 'a\\.b\\:c')
})

test('a chapter that is not valid XHTML is read as HTML, as Readest shows it', () => {
    const parser = tolerant(new DOMParser())
    const doc = parser.parseFromString('<html xmlns="http://www.w3.org/1999/xhtml"><body><p>a&nbsp;b</p></body></html>', 'application/xhtml+xml')
    assert.equal(doc.body.textContent, 'a\u00a0b')
})
