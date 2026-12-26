# Check-in service (for the owner of the project, not for board owners)

Boards on 2.7.0 or later send their board ID, product and version here once a day, so the
project can see how many boards there are and which version each runs. From 2.10.0 they also say
whether Home Assistant is used. Nothing else is sent
or kept. It runs free on Cloudflare.

## Set it up once (about ten minutes, all in a web browser)

1. Go to https://dash.cloudflare.com/sign-up and make a free account. Confirm the email.
2. On the left choose **Storage & Databases**, then **KV**. Press **Create a namespace**, name it
   `turbodmd-boards`, press **Add**.
3. On the left choose **Workers & Pages**. Press **Create**, then **Create Worker** (the
   "Hello World" one). Name it `turbodmd-checkin` and press **Deploy**.
4. Press **Edit code**. Delete everything in the editor, paste the whole of `worker.js` from this
   folder, press **Deploy**.
5. Go back to the Worker's page, open **Settings**, then **Bindings**, press **Add**, choose
   **KV namespace**. Variable name: `BOARDS` (capitals). Namespace: `turbodmd-boards`. Save.
6. Still under **Settings**, open **Variables and Secrets**, press **Add**. Type: **Secret**.
   Name: `ADMIN_PASSWORD`. Value: a password of your own choosing. Save and deploy.
7. The Worker's address is shown at the top of its page, like
   `https://turbodmd-checkin.YOURNAME.workers.dev`. Open it in a browser: it asks for a user name
   (type anything) and the password from step 6, then shows "0 boards have checked in".
8. Give that address to the TurboDMD Family project. It goes, with `/checkin` on the end, into
   `release-notes/checkin-url.txt` in both repositories; boards pick it up from the update feed
   within the hour, with no new board version needed.

## Put in a newer `worker.js` later

Open the Worker, press **Edit code**, delete everything, paste the whole of the new `worker.js`,
press **Deploy**. The list of boards is kept. Until this is done, the page works as before and
simply does not show anything new the boards send.

## Limits of the free plan
100,000 requests and 1,000 stored changes a day: enough for several hundred boards.
