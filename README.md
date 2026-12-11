# PersistPal.com
https://persistpal.com/

## About the project
PersistPal is a fansite for players of Zombie MMORPG video game 'Persist Online'.

## Features
The site is a large collection of features to help with the day-to-day life of the players, in the form of tools, guides and information.

## Contact
Through our Discord server:
discord.gg/kbjqY2VRa9

## Application Techstack
HTML (Generated with Jekyll), CSS (SASS) and plain JavaScript.

## Hosting
The site is hosted on GitHub Pages.

## Linking to a map preview

Place the quest markers on the Interactive Map and copy the share link. Add the preview include once per page, then use a link include wherever the preview should open. Paste the copied URL as-is. The optional title appears at the top of the preview. Every map preview link uses the label `Map Preview`.

```liquid
{% include map-preview-link.html url="https://persistpal.com/map/?marker=400%2C400%2Cblue" title="Quest item location" %}
{% include map-preview.html %}
```
