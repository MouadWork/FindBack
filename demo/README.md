# Try FindBack

FindBack runs in your browser with 12 demo posts. There is nothing to configure: no key, no
registration, no Firebase project. Whatever you do stays in your own copy and disappears when it stops.

## Start it

**In the browser, with GitHub Codespaces.** You need a GitHub account.

1. Open **[codespaces.new/MouadWork/FindBack](https://codespaces.new/MouadWork/FindBack?quickstart=1)**
   and press **Create codespace**.
2. The first start builds everything and takes several minutes. FindBack then opens in a new tab.
3. No new tab? Your browser blocked it. Hold **Ctrl** (**Cmd** on a Mac) and click the address in the
   terminal at the bottom, or open the **Ports** tab and press the globe next to **FindBack**.

It uses the free Codespaces hours of your own GitHub account. When you are done, delete the codespace
on [github.com/codespaces](https://github.com/codespaces).

**On your computer, with Docker.** In a copy of this repository:

```shell
docker build -f demo/Dockerfile -t findback-demo .
docker run --rm -p 8600:8600 findback-demo
```

Then open **http://localhost:8600**. `Ctrl+C` stops it.

## A tour in about 5 minutes

You play two people: **Sara**, who lost her earbuds, and the **help desk**, which found some.

1. **Sign in** > **Use the quick demo sign-in** > **Sara (student)**.
2. **Matches:** choose *Black wireless earbuds* and press **Compare details (no AI)**. Open the found
   earbuds that it suggests.
3. **Claim them:** answer the finder's question and press **Send my claim**.
4. **Sign out**, then sign in the same way as **Campus help desk**.
5. **Claims:** read Sara's answer and press **Accept**, then **Open chat** and write a message.
6. Press **Item handed over** and confirm. The post is now *Returned*.
7. **Report an item**, with a photo of your own that shows several things. **Check this photo** finds
   them with YOLOX; choose yours or draw a box, then drag over anything that should be blurred.

## What is different from the real app

| | Here | With the owners' setup |
|---|---|---|
| Accounts and posts | Firebase emulators inside the container, gone when it stops | Firebase Authentication and Cloud Firestore |
| Object detection, blur editor, claims, chat | The same | The same |
| Smart search, ownership questions, chat safety check | Fixed rules | Google Gemini, when the user agrees |
| "Suggest details from the photo", AI check of matches | Off | Google Gemini, when the user agrees |

**To turn Gemini on here,** use your own free key from
[Google AI Studio](https://aistudio.google.com/apikey): as the Codespaces secret
`FINDBACK_GEMINI_API_KEY` for this repository, or with
`docker run --rm -p 8600:8600 -e FINDBACK_GEMINI_API_KEY=your-key findback-demo`.
