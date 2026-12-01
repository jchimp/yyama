"""Server processes (PRD 4.5).

Keep this file free of imports. The files, installer and profiles features import
`yyama.server.liveness`, which loads this package first; an import of `manager` here would
load those features again and make an import cycle.
"""
