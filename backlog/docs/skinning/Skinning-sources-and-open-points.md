---
id: doc-7
title: 'Skinning: sources and open points'
created_date: '2026-12-25T13:16:35Z'
labels:
  - skin
---
Links behind the keys in the skinning documents, and what stayed open.

## 6. Open points

- Placement of shoulder and hip joints in numbers: HippyDrome (Brian Tindall) is offline and shut out of the web archive. The paid book *The Art of Moving Points* is probably the best source; not read.
- The God of War Ragnarök talk on joint-based skin (GDC 2023) has only its summary in public [GDC]. Not seen.
- Reddit: search was closed, so only a few threads were read. The shoulder thread with 462 points has praise and no method [R-2].
- To test in Maya 2027 without a window: `ngSkinTools2.api`. `geomBind` fails there, `bakeDeformer` works.
- Measured data in [LIDA] comes from one author's characters. The ±cm values must be scaled to the model.

---

## 7. Links

**Craft**
- [AD-U] https://help.autodesk.com/cloudhelp/2015/ENU/3DSMax-Tutorial/files/GUID-5FC55910-D704-47E8-A11A-2DC9A2B8BA3B.htm
- [AD-L] https://help.autodesk.com/cloudhelp/2018/ENU/3DSMax-Tutorial/files/GUID-4F676CAA-1C0A-465F-BD0E-19AF4B1F0B14.htm
- [AD-HAND] https://help.autodesk.com/cloudhelp/2017/ENU/Maya/files/GUID-99A8D786-4A4C-4280-A130-27D2B5F004C6.htm
- [FIG] https://www.3dfiggins.com/writeups/paintingWeights/
- [FIG-T] https://www.3dfiggins.com/writeups/forearmTwist/
- [CAVE10] https://caveacademy.com/wiki/post-production-assets/rigging/rigging-training/introduction-to-rigging-course/10-skinning/
- [CAVE04] https://caveacademy.com/wiki/post-production-assets/rigging/rigging-training/introduction-to-rigging-course/04-rigging-the-shoulders-and-the-arms/
- [SES] https://documents.sessions.edu/eforms/courseware/coursedocuments/charactersetup/lesson3.html
- [PC1] https://polycount.com/discussion/189316/how-to-deal-with-skinning-on-characters-shoulder
- [PC2] https://polycount.com/discussion/49938/still-confused-shoulder-details
- [TPOSE] https://polycount.com/discussion/102051/is-t-pose-obsolete
- [TA1] https://www.tech-artists.org/t/shoulder-and-hip-rigging-advice-discussion/4529
- [TA2] https://www.tech-artists.org/t/deformation-issues/1977
- [TA3] https://www.tech-artists.org/t/which-is-better-for-rigging-a-pose-or-t-pose/18456
- [SHIP] http://petershipkov.com/development/shoulderrig/shoulderrig.htm
- [BRE] https://sol-g-brennan.medium.com/rigging-tips-methods-for-extra-character-deformation-in-game-dev-e4c0e89e7b00
- [LEH] https://www.tumblr.com/samleheny/168917895499/shoulder-rigging-woes
- [U2] https://www.slideshare.net/naughty_dog/uncharted-2-character-pipeline
- [PLU] https://www.pluralsight.com/resources/blog/software-development/rigging-guideline-artist-whats-important-good-rig
- [BUG] https://ucbugg.github.io/learn.ucbugg/skinning/
- [TRAJ] https://conceptartempire.com/skinning-workflow-tips-maya/ (Ben Traje)
- [WIKI] https://sites.google.com/site/mayariggingwiki/skinning-notes
- [TRUE] https://truetech.dev/games-development/services/rigging-animation/skinning-and-weight-painting-for-game-models.html (a studio's sales page)
- [SORC] https://sorceress.games/blog/rig-with-auto-rig-for-game-characters-weight-check (a product page)
- [MEK] https://mekaigames.com/devlog/blender-rig-animate-game-character
- [ARI] https://ariserigging.com/docs/attachments/helperjoints/
- [BA1] https://blenderartists.org/t/is-it-possible-to-achieve-complex-shoulder-deformation-with-only-bones/1634616
- [CAO] https://diglib7.eg.org/bitstream/handle/10.2312/egs20241018/03_egs20241018.pdf
- [GDC] https://gdcvault.com/play/1029203/Joint-Based-Skin-Deformation-in

**Epic**
- [MH-BODY] https://dev.epicgames.com/documentation/metahuman/metahuman-stylized-character-body-rig-editing
- [MH-CHG] https://dev.epicgames.com/documentation/metahuman/metahuman-asset-changes
- [MH-DNA] https://dev.epicgames.com/documentation/metahuman/metahuman-dna-rig-definition-and-rig-operation
- [ML] https://dev.epicgames.com/documentation/en-us/unreal-engine/how-to-use-the-machine-learning-deformer-in-unreal-engine
- [UE] https://dev.epicgames.com/documentation/en-us/unreal-engine/skeleton-editing-in-unreal-engine
- [UE-PY] https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/SkinWeightModifier
- [COS] https://cosindra.ai/guides/ue5-manny-skeleton (third party)
- [MH-1103] https://github.com/fernandotonon/QtMeshEditor/pull/1103 (third party, reads Epic's file)
- [MH-130] https://github.com/Mesh-Wrights/MetaHumanForBlender/pull/130
- [MH-134] https://github.com/Mesh-Wrights/MetaHumanForBlender/pull/134
- [MH-209] https://github.com/Mesh-Wrights/MetaHumanForBlender/pull/209

**Joint motion**
- [CDC] https://archive.cdc.gov/www_cdc_gov/ncbddd/jointrom/index.html
- [AAOS] https://goniometer.io/range-of-motion (a chart that cites AAOS; the original is a book)
- [LUD] https://pmc.ncbi.nlm.nih.gov/articles/PMC2657311/
- [RHY] https://ouhsc.edu/bserdac/dthompso/web/namics/scapryme.htm

**Tools**
- [BIND] https://help.autodesk.com/cloudhelp/2027/ENU/Maya-CharacterAnimation/files/GUID-CF2C698A-44BB-4CA0-BCB9-DB36500DA812.htm
- [VOX] https://help.autodesk.com/cloudhelp/2018/ENU/MayaLT-CharacterAnimation/files/GUID-5EFDB81B-E332-4D6C-B1BB-0B989AD2F2C7.htm (falloff default 0.2: search summary of the 2016 page)
- [GEOM] https://help.autodesk.com/cloudhelp/2027/ENU/Maya-Tech-Docs/CommandsPython/geomBind.html
- [BAKE] https://help.autodesk.com/cloudhelp/2023/ENU/Maya-Tech-Docs/CommandsPython/bakeDeformer.html and https://help.autodesk.com/cloudhelp/2026/ENU/Maya-CharacterAnimation/files/GUID-DD430C9B-95E7-4EBB-8D2B-A566018B4AC4.htm
- [ST-NEW] https://help.autodesk.com/cloudhelp/2027/ENU/Maya-WhatsNew/files/GUID-46722737-9D1C-41BA-85D0-83F7F3D13682.htm
- [ST-API] https://help.autodesk.com/cloudhelp/2027/ENU/Maya-DEVHELP/files/Maya-Python-API/Maya_DEVHELP_Maya_Python_API_ngSkinTools2_html.html
- [ST], [ST-COMPAT] Skin Tools overview, quickstart and compatibility pages in the Maya 2027 help (compatibility page id begins B5E373C5)
- [NG] https://marketplace.autodesk.com/apps/e97508b4-58a2-43d0-a14b-0b7176b04065
- [ADV] https://www.animationstudios.com.au/advanced-skeleton
- [VHD] https://superhivemarket.com/products/voxel-heat-diffuse-skinning
- [ARP] https://superhivemarket.com/products/auto-rig-pro
- [VOL] https://superhivemarket.com/products/volume-weight-tool/docs
- [ACC] https://www.cgchannel.com/2025/07/rig-and-animate-3d-characters-for-free-with-accurig-2-0/
- [ACC-F] https://forum.reallusion.com/PrintTopic522024.aspx
- [MIX] https://community.adobe.com/questions-696/mixamo-does-a-poor-job-of-skinning-and-rigging-models-589372
- [R-1] https://www.reddit.com/comments/1wgtnnj
- [R-2] https://www.reddit.com/comments/1t325b9

**Agents**
- [BA] https://arxiv.org/html/2612.19785v1
- [AGF] https://arxiv.org/html/2611.30013v1
- [WS] https://arxiv.org/html/2611.38609
- [MMCP] https://github.com/mattiaburati/maya-mcp and its `skills/maya-mcp/references/skinning.md`
- [GG] https://github.com/GimbalGoats/GG_MayaMCP
- [LIDA] https://github.com/Lida-V/3DCharaMakeSkills-Lida (`mesh-weight.md`, `knee-edge-placement.md`, `rig-motion.md`)
- [RIG] https://github.com/epinnock/rig-worker
- [DEEP] https://github.com/windoliver/deepbuild/issues/1614
- [EL4] https://www.typingmind.com/skills/el4cteo-blender-character-rigging
- [AM-2800] https://github.com/samchon/automovie/issues/2800
- [WH] https://github.com/mhvnsnt/western-heart/pull/273
