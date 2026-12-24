// The parts of Readest's own sync API this needs. It isn't a published interface.
const API = 'https://web.readest.com/api'
const BATCH = 100

export const readestClient = (token, fetch = globalThis.fetch) => {
    const call = async (path, options = {}) => {
        const response = await fetch(API + path, {
            ...options,
            headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        })
        const body = await response.json().catch(() => ({}))
        if (!response.ok) throw new Error(`Readest answered ${response.status}: ${body.error ?? path}`)
        return body
    }
    const push = async (book, notes) => {
        for (let i = 0; i < notes.length; i += BATCH) await call('/sync', {
            method: 'POST',
            body: JSON.stringify({ notes: notes.slice(i, i + BATCH)
                .map(n => ({ ...n, bookHash: book.book_hash, metaHash: book.meta_hash })) }),
        })
    }
    return {
        push,
        remove: (book, notes) => {
            const now = Date.now()
            return push(book, notes.map(n => ({ ...n, updatedAt: now, deletedAt: now })))
        },
        books: async () => (await call('/sync?since=0&type=books')).books ?? [],
        notes: async () => (await call('/sync?since=0&type=notes')).notes ?? [],
        download: async book => {
            const { files } = await call(`/storage/list?bookHash=${book.book_hash}`)
            const key = files.find(f => f.file_key.toLowerCase().endsWith(`.${book.format.toLowerCase()}`))?.file_key
            if (!key) throw new Error('its file is not in Readest\'s cloud storage')
            const { downloadUrl } = await call(`/storage/download?fileKey=${encodeURIComponent(key)}`)
            const response = await fetch(downloadUrl)
            if (!response.ok) throw new Error(`download failed with ${response.status}`)
            return Buffer.from(await response.arrayBuffer())
        },
    }
}
