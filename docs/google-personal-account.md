# Connect a personal Gmail to Varys

Your work sign-in stays as it is. This adds a second one, called `personal`: Varys can read that mailbox and write drafts in it, and read, make and edit your Google Sheets. It never sends mail, and never deletes or shares a sheet. A sheet it didn't make changes only after your yes to that edit.

About 10 minutes. **Steps 1 to 3 can be done now.** Step 4 needs the Varys update that adds `--account personal` installed first.

**Already have a file in place?** Skip to [Check what you have](#check-what-you-have).

## 1. Make the app, as your personal account

Start with a **new** project, not one you already have. An existing project set to Internal shows "Make external?" and then asks for a homepage and a privacy policy address. A new one in Personal mode asks for neither.

1. Open a new Incognito window and sign in at <https://console.cloud.google.com> with your **personal Gmail**. Check the picture at the top right: it must not be the work account. A first visit asks you to accept Google Cloud's terms, and Google may ask you to turn on 2-Step Verification. No billing or card is needed; skip any free-trial offer.
2. In the same window open <https://console.cloud.google.com/auth/overview/personal>. This is Google's **Personal mode**: the app works only for the account that made it, the sign-in doesn't end after 7 days, and there is no "unverified app" warning.
3. Let it create a new project (`personal-mode-app` is fine).
4. Application type: **Desktop app**, not Web application: a Web client can't sign in here. Name: `Varys`.
5. Tick **Use this client for an AI-powered agent**. It is what Varys is; it gives no extra access.
6. Accept the terms, then **Continue**.
7. In "OAuth client created", press **Download JSON** before you close it. Google shows the secret only this once.

## 2. Turn on the Gmail and Sheets APIs

1. Still in that window: menu **APIs & Services → Library**. Check that the project at the top is the one from step 1.
2. Search `Gmail API`, open it, press **Enable**. Do the same for `Google Sheets API`. Nothing else: Calendar and Drive stay off.

## 3. Put the file in place

In a terminal. This moves the newest downloaded client file, and makes it readable only by you:

```
mkdir -p ~/.config/varys
mv "$(ls -t ~/Downloads/client_secret*.json | head -1)" ~/.config/varys/google-client-personal.json
chmod 600 ~/.config/varys/google-client-personal.json
```

Check that it is a Desktop client. This prints one word and no secret:

```
grep -oE '"(installed|web)"' ~/.config/varys/google-client-personal.json
```

`"installed"` is right. `"web"` is the wrong kind: in the same project open **Google Auth Platform → Clients → Create client → Desktop app**, download that one, and repeat this step.

Don't paste the file or its contents into a chat.

## 4. Sign in (after the Varys update is installed)

```
~/.local/share/varys-app/bin/q google login --account personal
```

1. The browser opens Google's page. Choose the **same personal Gmail** as in step 1.
2. Tick all three permissions:
   - **View your email messages and settings**: reading and searching.
   - **Manage drafts and send emails**: drafts. Google has no draft-only permission, so its words include sending. Varys refuses every send; you send from Gmail.
   - **See, edit, create, and delete all your Google Sheets spreadsheets**: Google's words again; Varys refuses to delete one.
3. Check it:

```
~/.local/share/varys-app/bin/q google doctor --account personal
```

It should end with `OK`. A work address is refused here, and nothing is saved.

## Check what you have

For a client file made another way, two things in the console, in its project and as your personal Gmail:

1. **Google Auth Platform → Audience.** User type **Personal**, or **External** with status **In production**: fine. External and **Testing**: press **Publish app → Confirm**, or the sign-in ends after 7 days.
2. **APIs & Services → Library**, `Gmail API` and `Google Sheets API`: each should say **Manage** or "API enabled". If one says **Enable**, press it.

`doctor` can't always see a 7-day sign-in at once: Google doesn't promise to say so. In the first week it gives the date it would end and where to look; if Google does end it then, it says that was the reason.

## If something goes wrong

| You see | Do this |
|---|---|
| `client_user_mismatch` | You chose another Google account. Run step 4 again with the one that made the app. |
| "Make external?", with a homepage and privacy policy to fill in | You are in an existing Internal project. Leave it, and start step 1 with a new project. |
| "… is a Web client; it has to be a Desktop app one" | Step 3's check: make a Desktop client in the same project. |
| `access_denied`, or a page saying the app is being tested | Audience → **Publish app**, then step 4 again. |
| "Gmail API has not been used in project … or it is disabled" | Step 2, in the right project. Wait a minute, then run the doctor again. |
| "not saved: Google didn't give …" | A box was left unticked. Run step 4 again and tick all three. |
| The Personal mode page isn't there for you | Use the other way, below. |
| It stops working after you change your Google password | Expected: Google ends sign-ins that cover Gmail. Run step 4 again. |

To take the access away at any time: <https://myaccount.google.com/permissions>, choose the app, remove it.

## The other way: an External app

Only if Personal mode isn't offered. A project can't be switched between the two later, so start a new one.

1. Console, as your personal Gmail: create a project, for example `varys-personal`.
2. Enable the two APIs (step 2 above).
3. Menu **Google Auth Platform → Get started**. App name `Varys`, your personal Gmail as support email, audience **External**, your personal Gmail as contact, agree, **Create**.
4. **Audience → Publish app → Confirm**, until the status says **In production**. Don't skip it: while it says Testing, Google ends the sign-in after 7 days. Ignore the offer to submit it for verification.
5. **Clients → Create client → Desktop app**, tick the AI-agent box, **Create**, **Download JSON**.
6. Steps 3 and 4 above. This way Google shows **"Google hasn't verified this app"**. That is expected for an app only you use: press **Advanced**, then **Go to Varys (unsafe)**. Continue only if you started this sign-in yourself, just now.

## Checked against Google's pages, 26 Dec 2026

- [Personal mode and its setup](https://support.google.com/cloud/answer/15544987)
- [Audience, publishing status, the 7-day limit](https://support.google.com/cloud/answer/15549945)
- [Clients, the secret shown once, the AI-agent box](https://support.google.com/cloud/answer/15549257)
- [Unverified apps](https://support.google.com/cloud/answer/7454865)
- [Gmail's permissions](https://developers.google.com/workspace/gmail/api/auth/scopes)
- [When a sign-in ends](https://developers.google.com/identity/protocols/oauth2)

The pages were read, not clicked through: button names may differ slightly in the console.
