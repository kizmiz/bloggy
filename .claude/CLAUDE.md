So the plan is to build a research tool for content creation. 
The first version will focus on using text and manim tool (add it as a dependency)

The idea is to build a cli tool/also make it web ui accessible that can help people draft content by researching the web thoroughly. 
It can be connected to Wordpress(for starters) and also publish the content on people's behalf. 

The main thing is the research improve loop where the user can reject the research and provide feedback there. The feedback can be text or pre-populated buttons which the article comes with. 

Ideas which are accepted also come with the same. 
It creates a self-feedback loop on what went right and what went wrong. 

All articles and feedback content is used to draft the system prompt that researches and drafts the articles to be shown. 

Now organisation. It can't be just a long list of articles. 
What we need is an ontology discovery mechanism where articles are divided into categories and then assigned a main category and sub-categories or tags. 

On the navigation page the user can either look their ideas by the main category or via tags or filter the tags under their main category. 
They can revisit rejected or approved ideas. If the article is published via the tool itself, it marks as published or the user can mark it themselves as published. 
Published articles are also a feedback signal that the user approved them.
With connectors to wordpress etc, the tool can also track of views etc for a dense feedback signal. 
Each article drafter has 3 agents:
1. Researcher
2. Drafter
3. SEO specialist and Agentic engine optimisation specialist. 

The first two are self-explanatory, they help with researching and then drafting. Then comes the seo specialist/aeo one which checks the wordings for reach and optimisation and sends a feedback to the drafter.

The crux of the tool is how its system prompt is auto-generated. We can't have a system prompt for all topics the user might be working on. 
So the elements of the system prompt has to be worked out by the topic or tags and organised in a way that its optimal for caching for cost savings. 


On set-up we need the user to describe themselves and their areas of interest. 
So when they launch bloggy init (which also opens a corresponding localhost or a bloggy init --cli opens a cli). The tool has to be able to be work with claude or any agent of their choice. So for example even if they use hermes, the hermes agent has to be able to be work with bloggy using its cli tooling. The UI is for the humans the CLI is for the agents or humans who prefer it. 

After each feedback, the user will have the option in the UI or in the cli to refine, refine mean use new feedback to update the system prompt elements. This another agent does it that takes the older system prompt elements tagged to the article draft and then looks at the new feedback and creates the new one. 

Even if they don't hit update, the default setting is auto update before new research. The number of research articles that the user wants at a time can also be configured, for starters it will be 1. More means more parallel 3 agent tasks will be spun up, capped out by the cores/2 to save the system. 

For the agentic backend we'll use langgraph and pydantic ai. for front-end use Typescript. 
All code, we'll also need a mascot which shows some animations while the agents work and in between steps. 

On UI start-up after the set-up page the default page is a claude style window where it just says what do we need to work on. And the user can attach images, documents as added reference for that research topic. All these are then viewable in the UI and can be opened through the cli also. 


You're encouraged to ask as many explanation questions as needed. 
ANTHROPIC_API_KEY has been provided, but we need to provide openai signin and claude signin and api set-up also to the users. 
The bloggy init should guide the user step by step.