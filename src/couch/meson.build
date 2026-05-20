configure_file(
  input:        'couch.in',
  output:       'couch',
  configuration: conf,
  install:      true,
  install_dir:  bindir,
  install_mode: 'r-xr-xr-x',
)

configure_file(
  input:         'const.py.in',
  output:        'const.py',
  configuration: py_conf,
  install:       true,
  install_dir:   moduledir,
)

python.install_sources(
  files(
    '__init__.py',
    'application.py',
    'main.py',
    'window.py',
    'aggregator.py',
    'async_loop.py',
    'db.py',
    'discovery.py',
    'input.py',
    'logging_setup.py',
    'metadata.py',
    'models.py',
    'paths.py',
    'profile.py',
    'source_manager.py',
    'trakt.py',
    'watchlist.py',
  ),
  subdir: meson.project_name(),
)

python.install_sources(
  files(
    'providers/__init__.py',
    'providers/base.py',
  ),
  subdir: meson.project_name() / 'providers',
)

python.install_sources(
  files(
    'providers/jellyfin/__init__.py',
    'providers/jellyfin/_auth.py',
    'providers/jellyfin/_helpers.py',
    'providers/jellyfin/_http.py',
    'providers/jellyfin/_items.py',
    'providers/jellyfin/_listings.py',
    'providers/jellyfin/_matching.py',
    'providers/jellyfin/_playback.py',
    'providers/jellyfin/jellyfin.py',
  ),
  subdir: meson.project_name() / 'providers' / 'jellyfin',
)

python.install_sources(
  files(
    'widgets/__init__.py',
    'widgets/image_loader.py',
    'widgets/profile_avatar.py',
    'widgets/quick_connect.py',
    'widgets/rail.py',
    'widgets/tile.py',
  ),
  subdir: meson.project_name() / 'widgets',
)

python.install_sources(
  files(
    'pages/__init__.py',
    'pages/detail.py',
    'pages/home.py',
    'pages/library.py',
    'pages/profile_picker.py',
    'pages/search.py',
    'pages/settings.py',
    'pages/setup.py',
  ),
  subdir: meson.project_name() / 'pages',
)

python.install_sources(
  files(
    'pages/playback/__init__.py',
    'pages/playback/_autoplay.py',
    'pages/playback/_controls.py',
    'pages/playback/_formatting.py',
    'pages/playback/_mpv.py',
    'pages/playback/_osd.py',
    'pages/playback/_pickers.py',
    'pages/playback/playback.py',
  ),
  subdir: meson.project_name() / 'pages' / 'playback',
)

python.install_sources(
  files(
    'dialogs/__init__.py',
    'dialogs/add_source.py',
    'dialogs/edit_profile.py',
    'dialogs/pin_entry.py',
    'dialogs/sign_in.py',
  ),
  subdir: meson.project_name() / 'dialogs',
)
