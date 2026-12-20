{
  lib,
  aria2,
  mimalloc,
}:

aria2.overrideAttrs (old: {
  patches = (old.patches or [ ]) ++ [
    ./patches/0001-options-unlock-connection-per-server-limit.patch
    ./patches/0002-download-retry-on-slow-speed-and-reset.patch
    ./patches/0003-option-add-option-to-retry-on-http-4xx.patch
    ./patches/0004-option-add-option-to-disable-want-digest-header.patch
    ./patches/0005-add-option-to-enable-mimalloc.patch
  ];
  buildInputs = (old.buildInputs or [ ]) ++ [ mimalloc ];
  configureFlags = (old.configureFlags or [ ]) ++ [ "--with-mimalloc" ];

  meta = old.meta // {
    description = "Aria2 with Aria2-Pro-Core enhanced feature patches";
    homepage = "https://github.com/antman666/Aria2-Pro-Core";
    license = lib.licenses.gpl3Plus;
  };
})
