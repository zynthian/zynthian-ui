#!/bin/bash
# CI (.github/workflows/zynlibs.yml): build each zynlib whose asset is not yet in the prebuilt release and upload
# it. Runs in the target distro's container; asset names come from zynlibs/prebuilt.sh, so the device computes
# the same name for the same sources. Needs gh with GH_TOKEN / GH_REPO set.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
source zynlibs/prebuilt.sh
TAG=$ZYNLIBS_PREBUILT_TAG

# Both architecture jobs may try to create the release at the same time: whichever loses just uses it.
if ! gh release view "$TAG" >/dev/null 2>&1; then
	gh release create "$TAG" --prerelease --latest=false --title "Prebuilt zynlibs" \
		--notes "Native zynlibs built by CI, downloaded by zynlibs/*/build.sh (see zynlibs/prebuilt.sh). Assets are named <lib>-<git tree hash>-<distro>-<arch>-f<format>.tar.gz." \
		|| gh release view "$TAG" >/dev/null || exit 1
fi
existing=$(gh release view "$TAG" --json assets --jq '.assets[].name') || exit 1

out=$(mktemp -d)
failed=0
for build in zynlibs/*/build.sh; do
	dir=$(dirname "$build")
	if ! id=$(zynlibs_prebuilt_id "$dir"); then
		echo "::error::$dir: cannot compute the prebuilt id (dirty checkout?)"
		failed=1
		continue
	fi
	if grep -qxF "$id.tar.gz.sha256" <<<"$existing"; then
		echo "$id: already published"
		continue
	fi
	echo "::group::$id"
	rm -rf "$dir/build"
	if ZYNLIBS_PREBUILT=0 "$build" Release && ls "$dir"/build/lib*.so >/dev/null 2>&1; then
		tar -czf "$out/$id.tar.gz" -C "$dir/build" $(cd "$dir/build" && ls lib*.so)
		(cd "$out" && sha256sum "$id.tar.gz" > "$id.tar.gz.sha256")
		# The checksum goes last: the device needs both, so a half-published asset is never used.
		if gh release upload "$TAG" "$out/$id.tar.gz" --clobber && gh release upload "$TAG" "$out/$id.tar.gz.sha256" --clobber; then
			echo "$id: published"
		else
			echo "::error::$id: upload failed"
			failed=1
		fi
	else
		echo "::error::$dir: build failed"
		failed=1
	fi
	echo "::endgroup::"
done
rm -rf "$out"
exit $failed
