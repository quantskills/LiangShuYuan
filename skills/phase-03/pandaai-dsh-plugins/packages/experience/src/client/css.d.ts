declare module '*.css?inline' {
  const css: string
  export default css
}

declare module '*?data-url' {
  const url: string
  export default url
}
