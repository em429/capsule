// Opens a book the way Readest does, so positions made here are the ones it reads.
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { webcrypto } from 'node:crypto'
import { JSDOM, VirtualConsole } from 'jsdom'
import { unzipSync, unzlibSync, strFromU8 } from 'fflate'
import { fake } from 'foliate-js/epubcfi.js'

// foliate-js expects it; Node has it from version 21.
Object.groupBy ??= (items, key) => Array.from(items).reduce((groups, item, i) => {
    (groups[key(item, i)] ??= []).push(item)
    return groups
}, {})
Map.groupBy ??= (items, key) => Array.from(items).reduce((groups, item, i) => {
    const k = key(item, i)
    return groups.set(k, [...groups.get(k) ?? [], item])
}, new Map())

// foliate-js escapes selectors with it, and only browsers have it.
globalThis.CSS ??= { escape: s => String(s).replace(/[^\w\u0080-\uffff-]/g, '\\$&') }

const { window } = new JSDOM('', { virtualConsole: new VirtualConsole() })
for (const name of ['DOMParser', 'XMLSerializer', 'Node', 'NodeFilter', 'document'])
    globalThis[name] ??= window[name]

const openEpub = async bytes => {
    const files = unzipSync(bytes)
    const { EPUB } = await import('foliate-js/epub.js')
    return new EPUB({
        entries: Object.keys(files).map(filename => ({ filename })),
        loadText: async name => files[name] ? strFromU8(files[name]).replace(/^\ufeff/, '') : null,
        loadBlob: async name => files[name] ? new Blob([files[name]]) : null,
        getSize: name => files[name]?.length ?? 0,
        sha1: async str => new Uint8Array(await webcrypto.subtle.digest('SHA-1', new TextEncoder().encode(str))),
    }).init()
}

/** A MOBI chapter that fails as XHTML is shown by Readest as HTML. */
export const tolerant = parser => ({
    parseFromString: (text, type) => {
        const doc = parser.parseFromString(text, type)
        return doc.getElementsByTagName('parsererror').length || !doc.documentElement?.namespaceURI
            ? parser.parseFromString(text, 'text/html') : doc
    },
})

const openMobi = async bytes => {
    const { MOBI } = await import('foliate-js/mobi.js')
    const book = await new MOBI({ unzlib: unzlibSync }).open(new Blob([bytes]))
    book.parser = tolerant(book.parser)
    return book
}

// The elements pdf.js's TextLayer puts in a page, in its order. Readest's later
// changes to it (wrapped line breaks, spaced words) don't move any position.
const textLayerPage = items => {
    const doc = window.document.implementation.createHTMLDocument('')
    const [, layer] = ['canvas', 'textLayer', 'annotationLayer'].map(name => {
        const div = doc.body.appendChild(doc.createElement('div'))
        if (name === 'canvas') div.id = name
        else div.className = name
        return div
    })
    for (const item of items) {
        if (item.str === undefined) continue
        if (item.str !== '') layer.appendChild(doc.createElement('span')).textContent = item.str
        if (item.hasEOL) layer.appendChild(doc.createElement('br'))
    }
    return doc
}

const openPdf = async bytes => {
    const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs')
    const root = dirname(createRequire(import.meta.url).resolve('pdfjs-dist/package.json'))
    const pdf = await pdfjs.getDocument({
        data: new Uint8Array(bytes), verbosity: 0, isEvalSupported: false,
        cMapUrl: join(root, 'cmaps/'), standardFontDataUrl: join(root, 'standard_fonts/'),
    }).promise
    return {
        sections: Array.from({ length: pdf.numPages }, (_, i) => ({
            createDocument: async () =>
                textLayerPage((await (await pdf.getPage(i + 1)).getTextContent()).items),
        })),
    }
}

const openers = { EPUB: openEpub, MOBI: openMobi, AZW3: openMobi, PDF: openPdf }

export const openBook = async (bytes, format) => {
    const book = await openers[format](bytes)
    return {
        sections: book.sections.map((section, i) => ({
            cfi: section.cfi ?? fake.fromIndex(i),
            href: typeof section.id === 'string' ? section.id : null,
            load: () => section.createDocument(),
        })),
    }
}
