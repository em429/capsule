import { JSDOM } from 'jsdom'
import { zipSync, strToU8 } from 'fflate'

export const htmlDoc = body => new JSDOM(`<html><head></head><body>${body}</body></html>`).window.document

/** A minimal EPUB with one spine item per body given. */
export const makeEpub = bodies => {
    const files = {
        mimetype: strToU8('application/epub+zip'),
        'META-INF/container.xml': strToU8('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'),
    }
    const items = bodies.map((body, i) => {
        files[`s${i}.xhtml`] = strToU8(`<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body>${body}</body></html>`)
        return `<item id="s${i}" href="s${i}.xhtml" media-type="application/xhtml+xml"/>`
    })
    files['c.opf'] = strToU8(`<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="u"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title><dc:identifier id="u">x</dc:identifier></metadata><manifest>${items.join('')}</manifest><spine>${bodies.map((_, i) => `<itemref idref="s${i}"/>`).join('')}</spine></package>`)
    return zipSync(files)
}

/** A one-font PDF with one page per list of lines. */
export const makePdf = pages => {
    const objs = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    const kids = []
    for (const lines of pages) {
        const stream = 'BT /F1 12 Tf 72 720 Td 14 TL ' + lines.map(l => `(${l}) Tj T*`).join(' ') + ' ET'
        const n = objs.length + 1
        objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${n + 1} 0 R >>`)
        objs.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`)
        kids.push(`${n} 0 R`)
    }
    objs[1] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${kids.length} >>`
    let out = '%PDF-1.4\n'
    const offsets = objs.map((o, i) => { const at = out.length; out += `${i + 1} 0 obj\n${o}\nendobj\n`; return at })
    const xref = out.length
    out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`
    out += offsets.map(o => `${String(o).padStart(10, '0')} 00000 n \n`).join('')
    out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`
    return new TextEncoder().encode(out)
}
