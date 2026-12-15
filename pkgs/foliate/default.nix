{
  stdenv,
  lib,
  fetchFromGitHub,
  meson,
  gettext,
  glib,
  gjs,
  ninja,
  gtk4,
  webkitgtk_6_0,
  gsettings-desktop-schemas,
  wrapGAppsHook4,
  desktop-file-utils,
  gobject-introspection,
  glib-networking,
  pkg-config,
  libadwaita,
}:

stdenv.mkDerivation (finalAttrs: {
  pname = "foliate";
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version;
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) rev;

  src = fetchFromGitHub {
    owner = "johnfactotum";
    repo = "foliate";
    inherit (finalAttrs) rev;
    inherit (builtins.fromJSON (builtins.readFile ./source.json)) hash;
    fetchSubmodules = true;
  };

  nativeBuildInputs = [
    desktop-file-utils
    gobject-introspection
    meson
    ninja
    pkg-config
    wrapGAppsHook4
  ];

  buildInputs = [
    gettext
    gjs
    glib
    glib-networking
    gsettings-desktop-schemas
    gtk4
    libadwaita
    webkitgtk_6_0
  ];

  meta = {
    description = "Simple and modern GTK eBook reader";
    homepage = "https://johnfactotum.github.io/foliate";
    license = lib.licenses.gpl3Only;
    maintainers = [ ];
    mainProgram = "foliate";
    platforms = lib.platforms.linux;
  };
})
