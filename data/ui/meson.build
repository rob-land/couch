blueprint_compiler = find_program('blueprint-compiler')

blueprint_sources = files(
  'window.blp',
  'help-overlay.blp',
)

blueprints = custom_target('blueprints',
  input:  blueprint_sources,
  output: '.',
  command: [blueprint_compiler, 'batch-compile', '@OUTPUT@', '@CURRENT_SOURCE_DIR@', '@INPUT@'],
)

# Copy raw resource inputs (CSS) into the build dir so gnome.compile_resources
# can find them next to the blueprint outputs.
style_css = configure_file(
  input:  'style.css',
  output: 'style.css',
  copy:   true,
)

# Provider logos (gresource-bundled). Each one has to be copied into
# the build dir under its expected subpath so gnome.compile_resources
# can find it via source_dir.
jellyfin_svg = configure_file(
  input:  'providers/jellyfin.svg',
  output: 'jellyfin.svg',
  copy:   true,
)

gresource = gnome.compile_resources(
  application_id,
  application_id + '.gresource.xml',
  gresource_bundle: true,
  install: true,
  install_dir: pkgdatadir,
  dependencies: [blueprints, style_css, jellyfin_svg],
  source_dir: [
    meson.current_build_dir(),
    meson.current_source_dir(),
  ],
)
