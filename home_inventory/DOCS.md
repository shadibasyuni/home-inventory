# Home Inventory

One app for what your household owns. Clothes covers photos, outfit ideas, a wear log, laundry and a shopping list. Storage covers rooms, boxes, what is in them and printable labels. Food is planned.

## Before you start

- You need **Home Assistant OS** on a 64-bit Raspberry Pi (Pi 4 or 5 recommended). Home Assistant Container can't install apps.
- Update Home Assistant to 2026.12.2 or later, then make a backup in **Settings > System > Backups**.

## Install

1. Go to **Settings > Apps > Install app**. In the top-right menu, select **Repositories**.
2. Paste this repository's GitHub address and select **Add**. Refresh the page if Home Inventory doesn't appear.
3. Open **Home Inventory** and select **Install**. Your Pi builds the app, so the first install can take several minutes.
4. In the **Configuration** tab, set both names. Turn on `clinical` for anyone who must be bare below the elbows at work. Check that the weather entity matches yours.
5. Start the app and turn on **Show in sidebar**.

If it doesn't start, copy the text in the **Log** tab.

## Connect the AI

1. Create an API key at the Claude Console and set a monthly spending limit. This is billed separately from a Claude subscription.
2. In **Settings > Devices & services > Add integration**, add **Anthropic** and enter the key there. Never paste it into a chat.
3. Add the **Model Context Protocol** client integration. Use the "AI connection address" shown in the app's **Log** tab.
4. Open the Anthropic integration, edit the conversation agent and turn on **Home inventory** under AI tools.
5. Try: "What should I wear to dinner on Saturday? Nothing I wore last week." or "Where are the Christmas lights?"

What you ask, and the details needed to answer, are sent to Anthropic. Saved photos are not sent.

## Adding clothes from a photo, screenshot or link

**Turn it on once**

1. In **Settings > Apps > Home Inventory > Configuration**, turn on **Show unused optional configuration options**.
2. Paste your Claude API key into `claude_api_key`, save and restart the app.
3. `claude_model` can stay as it is. `claude-sonnet-5-6` costs more and may be more accurate.

**Use it**

1. In **Clothes**, choose **Add clothes**, then **Photo or screenshot**. Pick up to 3 pictures of the same item, such as the item and its label.
2. Or paste a shop link and choose **Fill in from link**.
3. Check the details and save.

**White background**

Under any clothing photo, new or already saved, choose **White background**, then save. The original is kept, so **Show original background** brings it back. It runs on your own device and needs no key. It works best with one item laid flat on a plain surface of a different colour.

Some shops block apps from reading their pages. A screenshot works instead. The pictures you choose, or the shop page's text, are sent to Anthropic to be read, and are charged to your API account. Without a key, links still work in a simpler way.

## Storage

1. In **Storage > Places**, add the main areas, such as Loft or Garage.
2. Open an area and choose **Add a place inside** for each box or shelf.
3. Open a box and type what's in it, one thing per line. `Tent pegs x12` sets the quantity.
4. In **Labels**, download a PDF and print it at actual size on 8-per-page labels (99.1 x 67.7 mm, Avery L7165). This is easiest from a computer.
5. To see what's in a box, choose **Scan a label** in the app and photograph it. Your phone's own camera app won't open the box. You can also type the code, such as H004, into **Find**.

**Find** searches stored things, places and clothes together.

## Good to know

- **Wear this today** logs the outfit and moves shirts, polos, T-shirts, dresses and sports kit to the laundry. Undo is in the Worn tab.
- Outfit ideas work without AI.
- No port is opened on your home network. The page only answers Home Assistant.
- The app has no per-person privacy: anyone who can open it can see and edit everything in it. The other apps installed in Home Assistant can also reach its AI connection.
- Your data and photos are stored in the app and included in Home Assistant backups. Uninstalling the app can delete them, so back up first.
- To update, use **Update** on the app page when a new version appears. Home Assistant checks the version number in `home_inventory/config.yaml`.
