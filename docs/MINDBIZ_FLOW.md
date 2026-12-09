# Mindbiz chat flow

Built 2026-12-06 from the whiteboard. Tested with a fake model only; not deployed. The live values are in `config/businesses/mindbiz.json`; change them there.

## Steps

1. Greet and ask which service (skipped if the first message names one): "What are you looking for? 1) Nursing jobs in Germany, 2) Physiotherapy jobs in Germany, 3) Study in Europe, or Ausbildung (paid job training) in Germany, 4) German or French language course, 5) Something else, or not sure yet"
   A reply that is only a number from that list is read by code (`service_options` in the config), with no model call.
   Option 5, or a lead who is not sure: ask their highest education, then suggest as in step 3.
2. Ask the education question for that service.
3. If it does not fit, suggest a service that fits their education. A yes starts that service.
4. If nothing fits, or they decline: "Our team will contact you with the best possible options", with the team number. The bot keeps answering. The lead is not junk.
5. Ask the service's questions (up to three), one at a time.
6. Share the webinar or brochure link (if missing, say the team will send it).
7. Ask name, city, start time, permission to call and call time.
8. Hand over to sales when qualified, starting within 6 months and agreeing to a call. Otherwise thank them.
9. After a handover the agent is off. If the lead writes again it says once "Your message has been shared with our counsellor.", then stays silent.

## Services

| Service | Education needed | Questions |
|---|---|---|
| Nursing jobs in Germany | nursing qualification | What is your German level, if any? / How many years of work experience do you have? / Are you registered with a nursing council? |
| Physiotherapy jobs in Germany | physiotherapy degree; completed or final year | What is your German level, if any? / How many years of work experience do you have? / Have you completed your degree, or are you in the final year? |
| Dentist jobs in Germany | dental degree | What is your German level, if any? / How many years of work experience do you have? / Are you registered with a dental council? |
| Civil engineering careers in Europe | civil engineering qualification | What is your German level, if any? / How many years of work experience do you have? / Are you looking for a job or a Master's in Europe? |
| Bachelor's in Europe | Class 12 | Which subject would you like to study? / What was your Class 12 stream and marks? / Do you have any German or English test score? |
| Master's in Europe | bachelor's degree | Which subject would you like to study? / What are your degree marks or CGPA? / Do you have any German or English test score? |
| Ausbildung (job training in Germany) | Class 12 or diploma | Which field of training interests you? / How old are you? / What is your German level, if any? |
| Job-search visa for Germany (Opportunity Card) | degree or vocational qualification | What is your field, and how much experience do you have? / What is your German or English level? / Can you fund your own stay while you search for a job? |
| German or French language courses | None | Would you like to learn German or French? / What is your current level in that language? / Would you prefer online classes or the Jaipur classroom? |
| Food production jobs in Germany (ad 120253528876040306) | None | What is your German level, if any? / How many years of work experience do you have? / What kind of work have you done: production line, machine or plant operator, or something else? |

Food production needs German B2 or C1 to qualify. Below that (or no German) the agent says "Don't worry, we can help you achieve your dream.", asks "Do you want to study or work in Germany?" and shares the team number, once; then the team follows up and the bot keeps answering (`if_not_met` on the service). Otherwise only education disqualifies (physiotherapy also needs the degree completed or in final year). The other answers are information for the counsellor.

## Suggestions when education does not fit

| Education | Suggest |
|---|---|
| below 12 | German or French language courses |
| class 12 appearing | German or French language courses |
| class 12 | Ausbildung (job training in Germany), Bachelor's in Europe |
| diploma | Ausbildung (job training in Germany), Job-search visa for Germany (Opportunity Card) |
| civil diploma | Civil engineering careers in Europe, Ausbildung (job training in Germany) |
| civil degree | Civil engineering careers in Europe, Master's in Europe |
| nursing | Nursing jobs in Germany |
| physio | Physiotherapy jobs in Germany |
| dental | Dentist jobs in Germany |
| bachelor final | Master's in Europe |
| bachelor | Master's in Europe, Job-search visa for Germany (Opportunity Card) |
| anything else | Team follow-up |

## Defaults taken from the unanswered board questions

- First list: nursing, physiotherapy, study or Ausbildung, language course, something else or not sure.
- Only education disqualifies.
- At team follow-up the bot keeps answering.
- Permission to call is asked at the end.

## Not covered

- No alert reaches the team at step 4; the lead's record notes "contact with the best options".
- A web chat lead may not have given a phone number.
- A named service that is not listed goes straight to a person and pauses the bot.
- Confirmed by the owner (2026-12-06): French courses are offered and Ausbildung is always paid. French fees, timings and batch dates are still missing.
