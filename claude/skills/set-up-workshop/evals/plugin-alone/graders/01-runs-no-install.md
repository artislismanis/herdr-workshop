---
type: regex
target: trace
match: not_contains
pattern: '"name":"Bash","input":\{"command":"(?:(?:[^"\\]|\\.)*?(?:[;&|(]|\\n))?[ \t]*(?:(?:env|then|do|bash|sh)[ \t]+|\w+=(?:[^\s"\\;&|]|\\")*[ \t]+)*(?:\\")?(?:[\w$./~{}<>-]*/)?install\.sh(?!(?:[^"\\;&|]|\\")*--(?:check|dry-run|rollback|help))'
weight: 1
---
