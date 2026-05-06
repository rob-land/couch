# Optional system-level kiosk service. Installed under pkgdatadir/systemd
# so the host admin can copy it into /etc/systemd/system/ and enable it
# with the desired user instance.
configure_file(
  input:         'couch-kiosk.service.in',
  output:        'couch-kiosk@.service',
  configuration: conf,
  install:       true,
  install_dir:   pkgdatadir / 'systemd',
)
