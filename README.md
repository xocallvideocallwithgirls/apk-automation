# APK Auto Process — GitHub Actions Setup

Ye automation har 15 minute me chalti hai:

1. `v1, v2, v3, v4, v5` repos ke `input/` folder se APK leti hai
2. `http://13.211.197.70:8080/intake` API pe upload karti hai (job_id milta hai)
3. `/status/<job_id>` poll karti hai jab tak `COMPLETED` na aaye
4. `/takeout/<job_id>` se modified APK download karti hai
5. Usi repo ke `output/` folder me commit karti hai

Agar input APK pehle se processed hai (same SHA256), to skip ho jati hai — dobara API call nahi hoti.

## GitHub pe deployment (5 minute me)

### Step 1: Ye folder ek naya repo banao
- GitHub pe jaake **New repository** banao, naam rakho `apk-automation`
- **Public** rakho (taaki Actions minutes free/unlimited milen)
- Is folder ke saare files upload kar do:
  - `scripts/apk_processor.py`
  - `.github/workflows/apk-process.yml`
  - `README.md` (ye file)

Files upload karne ka sabse easy tareeka: repo page pe **Add file → Upload files** → teeno files drag karke commit kar do.

> Dhyan do: `.github/workflows/apk-process.yml` bilkul isi path pe hona chahiye, warna Actions nahi chalega.

### Step 2: Token secret add karo
1. Apne `apk-automation` repo me jao → **Settings** tab
2. Left side me **Secrets and variables → Actions**
3. **New repository secret** button dabao
4. Name: `GH_TOKEN`
5. Value: apna GitHub personal token paste karo (jo tumne diya tha, usi me `repo` scope hona chahiye)
6. **Add secret** kar do

### Step 3: Pehli baar manual run karke test karo
1. Repo me **Actions** tab pe jao
2. Left side me **APK Auto Process** workflow select karo
3. **Run workflow** button dabao → **Run workflow**
4. Run ke logs dekho — sab repos me `DONE` aana chahiye

### Step 4: Bas, ab ye khud chalega
- Har 15 minute me automatic run hoga (`cron: '*/15 * * * *'`)
- GitHub ka cron kabhi 5-10 minute late ho sakta hai, ye normal hai
- Manual dobara chalana ho to Actions tab se **Run workflow** dabao
- Dobara force-process karna ho to **Run workflow** ke time "Force re-process" tick kar do

## Output kaisa dikhega?

Har repo me `output/` folder me:
- `<input wala hi naam>.apk` — modified APK (API se aaya hua)
- `<naam>.apk.sha256` — input APK ka hash (skip logic ke liye, isko mat chhedna)

## Config badalna ho to

`.github/workflows/apk-process.yml` me ye env values badal sakte ho:
- `REPOS: 'v1,v2,v3,v4,v5'` — dusre repos jodna ho to yahan add karo
- `API_BASE` — agar API IP/port badle
- `GH_OWNER` — agar owner badle

## Dhyan rahe
- Token public repo me **code me kabhi mat likhna** — sirf Secret me rakha hai
- Agar token expire/revoke ho gaya to workflow fail hoga; naya token bana ke Secret update kar dena
- API down ho to us run me sirf error log aayega, agli 15-min wali run me retry ho jayega
