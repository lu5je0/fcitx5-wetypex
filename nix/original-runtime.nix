{
  lib,
  stdenv,
  fetchurl,
  runCommand,
  python3,
}:

let
  catalog = builtins.fromJSON (builtins.readFile ../data/runtime-profiles.json);
  profile = catalog.profiles.${catalog.default};
  archives = lib.unique (
    [ profile.dictionaries_archive profile.assets_archive ]
    ++ map (component: catalog.components.${component}.archive) (lib.attrValues profile.components)
  );
  arch = if stdenv.hostPlatform.isAarch64 then "arm64" else "x86_64";
  python = python3.withPackages (ps: [ ps.fonttools ps.pillow ]);
  sources = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../data/runtime-profiles.json
      ../data/wechat-emoticons.json
      ../scripts/runtime_catalog.py
      ../scripts/runtime_manager.py
      ../scripts/setup_runtime.py
      ../scripts/wechat_emoticons.py
      ../tools/prepare_macos_runtime.py
      ./prepare-runtime.py
    ];
  };
in
runCommand "wetypex-original-runtime-${profile.version}-${arch}" {
  nativeBuildInputs = [ python ];
} ''
  export WETYPE_RUNTIME_CACHE="$TMPDIR/archives"
  mkdir -p "$WETYPE_RUNTIME_CACHE"
  ${lib.concatMapStringsSep "\n" (name: let
    archive = catalog.archives.${name};
    zip = fetchurl { inherit (archive) url sha256; };
  in ''
    ln -s ${zip} "$WETYPE_RUNTIME_CACHE/${archive.sha256}.zip"
  '') archives}
  export PYTHONPATH="${sources}/scripts"
  python3 ${sources}/nix/prepare-runtime.py "$out" ${arch}
''
