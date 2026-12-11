const DEFAULT_HEADLINE_SOURCES = ['探索未至之境', 'Into the Unknown'] as const

function replaceHeadline(root: Node, headline: string, originals: Map<Text, string>): void {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let node: Node | null
  while ((node = walker.nextNode()) !== null) {
    const text = node.nodeValue ?? ''
    const source = text.trim()
    if (!DEFAULT_HEADLINE_SOURCES.includes(source as typeof DEFAULT_HEADLINE_SOURCES[number])) continue
    const textNode = node as Text
    if (!originals.has(textNode)) originals.set(textNode, text)
    textNode.nodeValue = text.replace(source, headline)
  }
}

/** Replace the Harness hero headline while keeping the change reversible. */
export function installHeroHeadline(headline: string): () => void {
  if (typeof document === 'undefined') return () => {}
  const root = document.body ?? document.documentElement
  const originals = new Map<Text, string>()
  replaceHeadline(root, headline, originals)
  const observer = new MutationObserver(() => { replaceHeadline(root, headline, originals) })
  observer.observe(root, { childList: true, characterData: true, subtree: true })
  return () => {
    observer.disconnect()
    for (const [node, original] of originals) {
      if (node.nodeValue === headline) node.nodeValue = original
    }
  }
}
