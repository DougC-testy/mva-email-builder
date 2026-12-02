# Musica Viva Australia In Schools email builder

Live at https://emailbuilder.musicaviva.com.au

## How the show dates stay current

- `index.html` is the builder. When it opens it loads `shows.json`.
- `shows.json` holds the tour dates and regions. **Do not edit it by hand.** It is rewritten every morning.
- `update_shows.py` reads the "Live In School Tour Dates" table on each show page of musicaviva.com.au and rewrites `shows.json`.
- `.github/workflows/update-shows.yml` runs that script every morning. To run it straight away: Actions tab, "Update show dates from the website", "Run workflow".
- `shows-config.json` holds what the website does not: the page address for each show, region names, "new" badges and known term week numbers.

The website is the source of truth. To change a date in the builder, change it on the website.

If the website cannot be read, or looks badly wrong, the job fails and `shows.json` stays as it was. The builder shows the date the dates were last checked.

## What still needs a manual change

- A brand new show (title, blurb, photo): add it to the builder and to `showPages` in `shows-config.json`.
- Term week numbers for new or changed dates: add them to `shows-config.json`, or type them into the yellow week box in the builder.
- Wording, layout, team contacts.
