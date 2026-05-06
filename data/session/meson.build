configure_file(
  input:        'couch-session.desktop.in',
  output:       'couch-session.desktop',
  configuration: conf,
  install:      true,
  install_dir:  datadir / 'wayland-sessions',
)

configure_file(
  input:         'couch-session-launcher.in',
  output:        'couch-session-launcher',
  configuration: conf,
  install:       true,
  install_dir:   pkgdatadir,
  install_mode: 'r-xr-xr-x',
)
