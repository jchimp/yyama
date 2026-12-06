# Settings for release.ps1 in this folder. This is the only release file a
# repo edits: release.ps1 is replaced whole when the template changes.
#
# Literal values only: strings in single quotes, $true or $false, and @()
# lists. No variables and no commands. Paths are repo-relative.
@{
    # Zip is named <ProjectName>-<version>.zip.
    ProjectName = 'yyama'

    # Where the version lives. release.ps1 reads and writes it.
    VersionFile = 'pyproject.toml'

    # Where the release notes live. -Tag and -Publish stop unless its newest
    # version section matches VersionFile, and that section becomes the release
    # notes. Set to '' to turn this off and let GitHub generate the notes.
    ChangelogFile = 'CHANGELOG.md'

    # The NAS share -Ship copies releases to. Each version lands in its own
    # folder, <NasRoot>\<ProjectName>\<version>\. Use a UNC path: a mapped
    # drive letter is not visible from an elevated shell. '' turns -Ship off.
    NasRoot = ''

    # Where the wheel and sdist land. This is python -m build's own default,
    # and it is safe to leave there because the release zip goes to release/,
    # not dist/.
    BuildDir = 'dist'

    # Test suite path. Set to '' to skip the test step entirely.
    TestPath = 'tests'

    # Extra files and directories folded into the zip alongside the build
    # output. A trailing slash means "recurse this directory"; it lands in the
    # zip under its own name. Every entry must exist or the release fails
    # before it builds.
    ExtraPayload = @(
        'README.md'
        'LICENSE'
    )

    # Which tool runs the tests and the build.
    #
    #   'auto'  'uv' when uv.lock exists at the repo root, otherwise 'pip'.
    #
    #   'pip'   <Python> -m pytest and <Python> -m build. Needs the build
    #           package installed in that interpreter's environment.
    #
    #   'uv'    uv run --locked pytest and uv build. Needs uv on PATH, and
    #           uv.lock committed and current. Python is not used.
    Builder = 'uv'

    # Interpreter used when Builder is 'pip'. Point it at a venv
    # (.venv\Scripts\python.exe) when the build backend is not installed
    # globally.
    Python = 'python'

    # How the release is packaged.
    #
    #   'zip'        Stage the wheel, the sdist and ExtraPayload into one
    #                archive.
    #
    #   'artifacts'  Upload the wheel and the sdist as they are, each with its
    #                own .sha256. Use this for a tool package - one with
    #                [project.scripts] that people install with
    #                `uv tool install` or `pipx install`. Both take a wheel URL
    #                straight off the release page, but neither can install
    #                from a zip with a wheel inside it. ProjectName and
    #                ExtraPayload are not used in this mode.
    PackageMode = 'artifacts'
}
