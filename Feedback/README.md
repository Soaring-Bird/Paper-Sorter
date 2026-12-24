# Teacher Feedback Portal (optional)

Static Firebase Hosting page that reads submissions written by the Flask app
(`submissions/{studentId}_{paperName}` with a `questions` subcollection) and
saves `teacherComment` / mark data back to Firestore.

## Setup

1. Create a Firebase project with Firestore and Firebase Hosting enabled.
2. Copy the web app config:

   ```bash
   cp public/firebase-config.example.js public/firebase-config.js
   ```

   Fill in the values from Firebase console → Project settings → General → Your apps.
   `public/firebase-config.js` is gitignored.

3. In the Flask app, set `FIREBASE_SERVICE_ACCOUNT_KEY_PATH` to a Firebase
   service-account JSON file (gitignored) and install `requirements-optional.txt`.
   Set `STUDENT_ID` and `STUDENT_NAME` per student.
4. Configure Firestore security rules and authentication appropriate for your
   class before deploying — the sample page has no login of its own.
5. Deploy:

   ```bash
   firebase deploy --only hosting
   ```

The portal expects the same collection/document shape that `app.py` writes; it
will show an empty list until at least one question is sent from the Flask app.
