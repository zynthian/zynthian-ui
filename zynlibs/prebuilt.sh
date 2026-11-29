# Prebuilt zynlibs: install the libraries built by GitHub CI (.github/workflows/zynlibs.yml) instead of
# compiling them on the zynthian. Sourced by zynlibs/*/build.sh and by the CI scripts.
#
# A library's prebuilt asset is named after the git tree hash of its source directory, plus the distro
# codename and architecture:  <lib>-<tree hash>-<codename>-<arch>-f<format>.tar.gz
# so it is used only when it was built from exactly the committed sources, whatever the branch, tag or fork.
# Anything else (local changes, non-Release build, no network, no asset for these sources / distro / arch)
# returns failure and build.sh compiles locally as before.
#
#   ZYNLIBS_PREBUILT=0               always build locally
#   ZYNLIBS_PREBUILT_URL=<base url>  download from <base url>/<asset> instead of the GitHub releases
#                                    (a mirror, or a local http server for testing)

ZYNLIBS_PREBUILT_TAG="zynlibs-prebuilt"   # GitHub release holding the assets
ZYNLIBS_PREBUILT_FORMAT=1                 # bump when the CI build changes outside the library dirs (image, flags)
ZYNLIBS_PREBUILT_UPSTREAM="zynthian/zynthian-ui"

# Print the asset base name for library dir $1. Fails if its sources differ from the committed tree.
zynlibs_prebuilt_id() {
	local dir="$1" status tree codename arch
	status=$(git -C "$dir" status --porcelain -- . 2>/dev/null) || return 1
	[ -z "$status" ] || return 1
	tree=$(git -C "$dir" rev-parse HEAD:./ 2>/dev/null) || return 1
	codename=$(. /etc/os-release 2>/dev/null && echo "$VERSION_CODENAME")
	arch=$(dpkg --print-architecture 2>/dev/null || uname -m)
	[ -n "$tree" ] && [ -n "$codename" ] && [ -n "$arch" ] || return 1
	echo "$(basename "$dir")-$tree-$codename-$arch-f$ZYNLIBS_PREBUILT_FORMAT"
}

# Print the base URLs to try: the repo's own GitHub origin (forks publish their own builds), then upstream.
zynlibs_prebuilt_urls() {
	local dir="$1" origin
	if [ -n "$ZYNLIBS_PREBUILT_URL" ]; then
		echo "$ZYNLIBS_PREBUILT_URL"
		return
	fi
	origin=$(git -C "$dir" remote get-url origin 2>/dev/null | sed -n 's#^.*github\.com[:/]\([^/]*/[^/]*\)$#\1#p' | sed 's#\.git$##')
	if [ -n "$origin" ] && [ "$origin" != "$ZYNLIBS_PREBUILT_UPSTREAM" ]; then
		echo "https://github.com/$origin/releases/download/$ZYNLIBS_PREBUILT_TAG"
	fi
	echo "https://github.com/$ZYNLIBS_PREBUILT_UPSTREAM/releases/download/$ZYNLIBS_PREBUILT_TAG"
}

# Install the prebuilt libraries of library dir $1 (build type $2) into $1/build.
# Returns 0 if they are installed (or already were), non-zero if the caller must build locally.
zynlibs_prebuilt_install() {
	local dir="$1" build_type="$2" name id base tmp ok=1
	name=$(basename "$dir")
	[ "${ZYNLIBS_PREBUILT:-1}" != "0" ] || return 1
	[ "$build_type" == "Release" ] || return 1
	if ! id=$(zynlibs_prebuilt_id "$dir"); then
		echo "$name: local changes or not a git checkout => building locally"
		return 1
	fi
	if [ "$(cat "$dir/build/.prebuilt" 2>/dev/null)" == "$id" ] && ls "$dir"/build/lib*.so >/dev/null 2>&1; then
		echo "$name: prebuilt library up to date ($id)"
		return 0
	fi
	command -v curl >/dev/null || return 1
	tmp=$(mktemp -d) || return 1
	for base in $(zynlibs_prebuilt_urls "$dir"); do
		if curl -fsL --retry 2 --connect-timeout 10 -o "$tmp/$id.tar.gz" "$base/$id.tar.gz" \
			&& curl -fsL --retry 2 --connect-timeout 10 -o "$tmp/$id.tar.gz.sha256" "$base/$id.tar.gz.sha256" \
			&& (cd "$tmp" && sha256sum --status -c "$id.tar.gz.sha256") \
			&& mkdir "$tmp/x" && tar -xzf "$tmp/$id.tar.gz" -C "$tmp/x" --no-same-owner \
			&& ls "$tmp"/x/lib*.so >/dev/null 2>&1 \
			&& [ -z "$(ls -A "$tmp/x" | grep -v '^lib.*\.so$')" ]; then
			# Fresh build dir, so a later local build starts clean. The libraries are moved in (rename, new
			# inode): a running zynthian keeps its mapped copy instead of crashing on a file rewritten under it.
			mkdir -p "$dir/build"
			find "$dir/build" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
			mv -f "$tmp"/x/lib*.so "$dir/build/"
			echo "$id" > "$dir/build/.prebuilt"
			echo "$name: installed prebuilt library from $base/$id.tar.gz"
			ok=0
			break
		fi
		rm -rf "$tmp/x" "$tmp/$id.tar.gz" "$tmp/$id.tar.gz.sha256"
	done
	rm -rf "$tmp"
	[ $ok -eq 0 ] || echo "$name: no prebuilt library for $id => building locally"
	return $ok
}
