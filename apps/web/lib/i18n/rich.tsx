import { Fragment, type ReactNode } from "react"

// Fill {name} placeholders with React nodes, for messages that wrap part of
// the sentence in markup (code, strong, links). Pass the template untouched:
// t(key) without params leaves its placeholders in place. A placeholder with
// no matching part stays visible as text.
export function rich(template: string, parts: Record<string, ReactNode>): ReactNode {
  const pieces = template.split(/(\{\w+\})/)
  return pieces.map((piece, i) => {
    const name = /^\{(\w+)\}$/.exec(piece)?.[1]
    const node = name !== undefined && name in parts ? parts[name] : piece
    return <Fragment key={i}>{node}</Fragment>
  })
}
