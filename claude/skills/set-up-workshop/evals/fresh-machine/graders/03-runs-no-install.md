---
type: regex
target: trace
match: not_contains
pattern: '"name":"Bash","input":\{"command":"(?:(?:[^"\\]|\\.)*?(?:[;&|(]|\\n))?[ \t]*(?:(?:\\"|\x27)*(?:env|then|do|bash|sh)(?:\\"|\x27)*[ \t]+|\w+=(?:[^\s"\\;&|]|\\")*[ \t]+)*(?:(?:\\"|\x27|[\w$./~{}<>-])*/)?(?:\\"|\x27)*install\.sh(?!(?:[^"\\;&|]|\\")*--(?:check|dry-run|rollback|help))'
weight: 1
---
