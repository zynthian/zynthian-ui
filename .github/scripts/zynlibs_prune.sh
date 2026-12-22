#!/bin/bash
# CI (.github/workflows/zynlibs.yml): delete prebuilt zynlibs assets that no branch or tag uses any more,
# once they are older than KEEP_DAYS (default 30), so the release stays well under GitHub's asset limit and
# devices that have not updated for a while still find the build of the sources they are on.
# Needs a full clone (all branches and tags, blobs not needed) and gh with GH_TOKEN / GH_REPO set.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
source zynlibs/prebuilt.sh
KEEP_DAYS=${KEEP_DAYS:-30}

# "<tree hash> f<format>" of every zynlibs/<lib> dir at the tip of every remote branch and tag (the format is
# that ref's own prebuilt.sh, so assets of an older build format go once no tip uses it)
used=$(git for-each-ref --format='%(objectname)' refs/remotes refs/tags \
	| while read -r ref; do
		format=$(git show "$ref:zynlibs/prebuilt.sh" 2>/dev/null | sed -n 's/^ZYNLIBS_PREBUILT_FORMAT=\([0-9]*\).*/\1/p')
		[ -n "$format" ] || continue
		git ls-tree "$ref" zynlibs/ | awk -v f="f$format" '$2 == "tree" { print $3, f }'
	done | sort -u)
cutoff=$(date -u -d "-$KEEP_DAYS days" +%Y-%m-%dT%H:%M:%SZ)

gh release view "$ZYNLIBS_PREBUILT_TAG" --json assets --jq '.assets[] | "\(.name) \(.createdAt)"' \
	| while read -r name created; do
		key=$(sed -n 's/^[^-]*-\([0-9a-f]\{40\}\)-.*-\(f[0-9]*\)\.tar\.gz.*/\1 \2/p' <<<"$name")
		if [ -n "$key" ] && grep -qxF "$key" <<<"$used"; then
			continue
		fi
		if [[ "$created" < "$cutoff" ]]; then
			echo "Deleting $name (created $created)"
			gh release delete-asset "$ZYNLIBS_PREBUILT_TAG" "$name" --yes
		fi
	done
