# Wardrobe

A family wardrobe for Home Assistant: photos, outfit ideas, a wear log, laundry status, a shopping list and an AI connection.

## Before you start

- You need **Home Assistant OS** on a 64-bit Raspberry Pi (Pi 4 or 5 recommended). Home Assistant Container can't install apps.
- Update Home Assistant to 2026.12.2 or later, then make a backup in **Settings > System > Backups**.

## Install

1. Go to **Settings > Apps > Install app**. In the top-right menu, select **Repositories**.
2. Paste this repository's GitHub address and select **Add**. Refresh the page if Wardrobe doesn't appear.
3. Open **Wardrobe** and select **Install**. Your Pi builds the app, so the first install can take several minutes.
4. In the **Configuration** tab, set both names. Turn on `clinical` for anyone who must be bare below the elbows at work. Check that the weather entity matches yours.
5. Start the app and turn on **Show in sidebar**.

If it doesn't start, copy the text in the **Log** tab.

## Connect the AI

1. Create an API key at the Claude Console and set a monthly spending limit. This is billed separately from a Claude subscription.
2. In **Settings > Devices & services > Add integration**, add **Anthropic** and enter the key there. Never paste it into a chat.
3. Add the **Model Context Protocol** client integration. Use the "AI connection address" shown in the app's **Log** tab.
4. Open the Anthropic integration, edit the conversation agent and turn on **Family wardrobe** under AI tools.
5. Try: "What should I wear to dinner on Saturday? Nothing I wore last week."

What you ask, and the clothing details needed to answer, are sent to Anthropic. Photos are not sent.

## Good to know

- **Wear this today** logs the outfit and moves shirts, polos, T-shirts, dresses and sports kit to the laundry. Undo is in the Worn tab.
- Outfit ideas work without AI.
- No port is opened on your home network. The page only answers Home Assistant.
- The app has no per-person privacy: anyone who can open it can see and edit both wardrobes. The other apps installed in Home Assistant can also reach its AI connection.
- Your data and photos are stored in the app and included in Home Assistant backups. Uninstalling the app can delete them, so back up first.
- To update, use **Update** on the app page when a new version appears. Home Assistant checks the version number in `wardrobe/config.yaml`.
