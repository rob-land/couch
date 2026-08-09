# Subscriptions (design)

Following creators on plugin sources — YouTube, PeerTube, Odysee, and
whatever else Grayjay speaks. Written 2026-08-08; the data model is
built, the surfaces below are the plan.

## What problem this solves

Plugin sources are feeds, not libraries (`Capability.FEED`). Their
home feed is whatever the plugin decides to show, which is fine for
browsing and useless for "what's new from the people I follow". That
is the daily-use question for this class of source, and today couch
can't answer it.

## Principles this has to respect

- **Content first, sources second.** You follow a *creator*, not a
  source. A channel's source is a badge on it, and the subscriptions
  rail merges creators from every plugin rather than sharding by
  source.
- **Subtraction.** No "manage subscriptions" mode. You subscribe where
  you meet the content, the same place you'd press play.
- **One job per screen.** A channel page lists that channel's videos.
  It does not also host settings, sorting, or a subscription manager.
- **No required configuration.** Subscriptions work with no accounts:
  they are couch's own list, stored locally per profile, not the
  plugin's server-side subscription list (which needs a login couch
  deliberately doesn't ask for).

## Where you subscribe

**1. From the thing you're watching (primary).** Every item a Grayjay
plugin returns already carries its `author` — id, name, url,
thumbnail. So a plugin video's detail page shows a channel row:

```
[avatar]  Kurzgesagt                       [ Subscribe ]
          PeerTube
```

This is the cheapest and most natural path: you subscribe to creators
you encounter, exactly as you would under a video anywhere else. It
needs no new plugin calls.

**2. From Search (secondary).** Search gains a **Channels** filter
chip beside All/Movies/Shows/Music. Channel results are wide cards
(avatar + name + source) whose OK opens the channel page. This needs
`searchChannels` wired through the Grayjay host.

Explicitly *not* a "paste a channel URL" form: typing a URL on a
remote is a punishment, and the two paths above cover the real cases.

## Where subscriptions live

**Home — "New from your subscriptions".** One rail, merged across
every source, newest first. This is the surface that justifies the
feature; it sits directly below Continue Watching.

**Library — a Channels tab.** Grid of subscribed channels (avatar,
name, source badge). Its job is management-by-browsing: open a channel,
or unsubscribe from its page.

**Channel page.** Avatar/banner, name, source badge, a
Subscribe/Subscribed toggle, and a grid of recent videos. Needs
`getChannelContents`.

## Refresh model

A household with fifty subscriptions must not fan out fifty plugin
calls every time Home appears.

- The merged feed is cached in SQLite with a per-channel fetch stamp.
- Home renders the cache immediately, then refreshes stale channels in
  the background and updates the rail in place.
- Staleness: 15 minutes. Manual refresh (the existing header button)
  forces all channels.
- Fan-out is bounded (a handful at a time) so a slow plugin can't
  stall the rest.

## Data model

`subscriptions` is per-profile — a kid profile has its own list, and
kid-mode rating caps still filter what the rail shows.

```
subscriptions(profile_id, source_id, channel_id,
              channel_name, channel_url, thumbnail_url, added_at)
    PRIMARY KEY (profile_id, source_id, channel_id)
```

Keyed by `(source_id, channel_id)` rather than URL: the same creator on
two instances is genuinely two channels, and URLs change.

## What's built vs. what's next

Built:

- Schema, `Channel`, and `SubscriptionStore` (subscribe / unsubscribe /
  toggle / is_subscribed / list, with a `subscriptions-changed` signal).
- `channel_from_item`, backed by the creator identity the Grayjay
  provider now attaches to every item.
- **Follow control on the detail page** of any plugin item — the
  primary path. Library items don't get one.
- **`get_channel_contents` / `search_channels`** on the Grayjay
  provider. A plugin that implements neither yields nothing rather
  than raising, so one uncooperative source can't break a merged feed.
- **"More from <creator>"** on the detail page of a plugin item —
  seeing someone else's work is the reason you'd follow them, so it
  sits next to the Follow control rather than behind another screen.
- **"New from your subscriptions"** on Home: merged, newest first,
  cached per channel with the TTL and bounded fan-out above, and it
  reloads itself when you follow or unfollow someone. A channel whose
  fetch fails serves its last result instead of blanking the rail.

Next, in order:
1. Library **Channels** tab listing followed creators — the management
   surface. (A dedicated channel page is now less urgent: the detail
   page's "More from" rail already covers browsing a creator.)
2. Search **Channels** chip on top of `search_channels`.
3. Persist the feed cache across restarts — it is in-memory today, so
   the first Home after launch still fans out.
