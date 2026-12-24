import { test } from 'node:test'
import assert from 'node:assert/strict'
import { indexSection, findText } from '../text.mjs'
import { htmlDoc } from './helpers.mjs'

const sections = (...bodies) => bodies.map(b => indexSection(htmlDoc(b)))
const found = hit => hit.ranges.map(r => [r.section, r.range.toString()])

test('finds text across elements despite different whitespace', () => {
    const hit = findText(sections('<p>One two</p><p>three <em>fo</em>ur five</p>'), 'two\n\nthree four')
    assert.equal(hit.tier, 'exact')
    assert.deepEqual(found(hit), [[0, 'twothree four']])
})

test('ignores quote styles, soft hyphens, line-break hyphens and ligatures', () => {
    const hit = findText(sections('<p>“Ef\u00adﬁcient” re-</p><p>ally isn’t</p>'), '"Efficient" really isn\'t')
    assert.equal(hit.tier, 'exact')
    assert.equal(hit.ranges[0].range.toString(), '“Ef\u00adﬁcient” re-ally isn’t')
})

test('falls back to letters only, keeping closing punctuation', () => {
    const hit = findText(sections('<p>The end<sup>12</sup> is near, friend.</p>'), 'The end is near friend.')
    assert.equal(hit.tier, 'letters')
    assert.equal(hit.ranges[0].range.toString(), 'The end12 is near, friend.')
})

test('matches both ends when the middle differs', () => {
    const start = 'alpha bravo charlie delta echo foxtrot golf '
    const end = ' hotel india juliett kilo lima mike november'
    const hit = findText(sections(`<p>${start}RUNNING HEADER${end}</p>`), start + end)
    assert.equal(hit.tier, 'ends')
    assert.equal(hit.ranges[0].range.toString(), `${start}RUNNING HEADER${end}`)
})

test('picks the occurrence nearest the hint and reports the ambiguity', () => {
    const s = sections('<p>again and again</p>', '<p>x again</p>')
    const hit = findText(s, 'again', { section: 1 })
    assert.equal(hit.ranges[0].section, 1)
    assert.equal(hit.occurrences, 3)
    assert.equal(findText(s, 'again', { section: 0, offset: 8 }).ranges[0].range.startOffset, 10)
})

test('splits a passage that runs over into the next section', () => {
    const hit = findText(sections('<p>start of the long</p>', '<p>sentence ends here</p>'), 'of the long sentence ends')
    assert.deepEqual(found(hit), [[0, 'of the long'], [1, 'sentence ends']])
})

test('gives nothing for text that is not there', () => {
    assert.equal(findText(sections('<p>abc</p>'), 'completely different'), null)
    assert.equal(findText(sections('<p>abc</p>'), '  '), null)
})

const s1 = 'The first sentence is quite long enough here.', s2 = 'The second sentence is also long enough here.'

test('finds the sentences of a passage that was cut together', () => {
    const skipped = 'Something left out that goes on and on. '.repeat(5)
    const hit = findText(sections(`<p>${s1} ${skipped}${s2}</p>`), `${s1} ... ${s2}`)
    assert.equal(hit.tier, 'pieces')
    assert.deepEqual(found(hit), [[0, s1], [0, s2]])
})

test('joins found sentences that are next to each other, and says when some are missing', () => {
    const hit = findText(sections(`<p>${s1} ${s2}</p>`), `${s1} ${s2} This third sentence is nowhere at all.`)
    assert.equal(hit.tier, 'partly')
    assert.deepEqual(found(hit), [[0, `${s1} ${s2}`]])
})

test('will not import a small part of a passage', () => {
    assert.equal(findText(sections(`<p>${s1}</p>`), `${s1} ${'Quite another sentence, found nowhere. '.repeat(4)}`), null)
})
