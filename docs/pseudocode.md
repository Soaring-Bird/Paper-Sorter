
PROCEDURE ExtractQuestionsWithClassification(pdfPath, outFolder, csvPath, dbPath, dpi, isScanned, startQNum)
    BEGIN
        allPageTexts <- NEW List OF String
        allMarkers <- NEW List OF Marker
        qPatterns <- DefineStandardQuestionNumberRegexPatterns()

        FOR i FROM 0 TO Length(pageImgs) - 1
            pageTxt, ocrWords, pageMrks <- CALL OCRImageAndFindMarkers(pageImgs[i], i, qPatterns)
            ADD pageTxt TO allPageTexts
            ADD ALL pageMrks TO allMarkers
        NEXT i

        validQMarkers <- CALL FilterAndSequenceMarkers(allMarkers, startQNum)
        IF IsEmpty(validQMarkers) THEN RETURN

        CALL AddVirtualEndOfDocumentMarker(validQMarkers, pageImgs, allPageTexts)
        dbEntries <- NEW List OF QuestionDbEntry

        FOR i FROM 0 TO Length(validQMarkers) - 2
            currQMarker <- validQMarkers[i]
            nextQMarker <- validQMarkers[i+1]

            qImgSeg, qTxtSeg <- CALL CropAndCombineQuestionSegments(currQMarker, nextQMarker, pageImgs, allPageTexts)

            IF IsEmpty(TRIM(qTxtSeg)) AND (qImgSeg IS NULL OR qImgSeg.height = 0) THEN
                CONTINUE FOR
            ENDIF

            CALL SaveQuestionContentToFiles(outFolder, currQMarker.num, qTxtSeg, qImgSeg)
            mod, iq, matchedKws <- CALL ClassifyQuestionText(qTxtSeg, classRules)

            newDbEntry <- NEW QuestionDbEntry
            newDbEntry.qNum <- currQMarker.num
            newDbEntry.module <- mod
            newDbEntry.iq <- iq
            newDbEntry.matchedKeywords <- ConvertListToString(matchedKws)
            ADD newDbEntry TO dbEntries
        NEXT i

        IF IsNotEmpty(dbEntries) THEN
            CALL SavePaperAndQuestionsToDatabase(dbPath, paperInfo, dbEntries)
        ENDIF
    END
END PROCEDURE

-- Helper Procedures and Functions (Medium Abstraction)

FUNCTION RenderPdfToImageList(filePath, dpi, isScanned) RETURNS List OF Image
    BEGIN
        doc <- OpenPdf(filePath)
        IF doc IS NULL THEN RETURN NEW List OF Image
        imagesOut <- NEW List OF Image
        FOR i FROM 0 TO GetPdfPageCount(doc) - 1
            pixmap <- RenderPdfPageToPixmap(doc, i, dpi)
            IF pixmap IS NOT NULL THEN
                img <- ConvertPixmapToGrayscaleImage(pixmap)
                IF isScanned THEN img <- ApplyScanPreprocessing(img)
                ADD img TO imagesOut
            ENDIF
        NEXT i
        CALL ClosePdf(doc)
        RETURN imagesOut
    END
END FUNCTION

PROCEDURE OCRImageAndFindMarkers(img, pageIdx, patterns) RETURNS String, OCRWordData, List OF Marker
    BEGIN
        ocrWordData <- PerformOcrForWordData(img)
        fullText <- PerformOcrForFullText(img)
        textMatches <- NEW List OF RawMatch
        markersOut <- NEW List OF Marker
        seenQNums <- NEW Set OF Integer

        FOR EACH pat IN patterns
            foundRegexMatches <- FindRegexMatchesInText(fullText, pat)
            FOR EACH match IN foundRegexMatches
                numVal <- ConvertStringToInteger(ExtractNumberStringFromRegexMatch(match))
                IF numVal IS VALID_INTEGER THEN
                    ADD (numVal, match.startIndex, match.fullMatchText) TO textMatches
                ENDIF
            NEXT match
        NEXT pat

        CALL SortList(textMatches, "by startIndex")

        FOR EACH candidateMatch IN textMatches
            IF candidateMatch.number IS IN seenQNums THEN CONTINUE FOR
            ADD candidateMatch.number TO seenQNums
            yCoord <- GetYPositionForNumberFromOCRWordData(ocrWordData, ConvertIntegerToString(candidateMatch.number))
            IF yCoord > 0 THEN
                newMarker <- NEW Marker(candidateMatch.number, pageIdx, yCoord, candidateMatch.startIndex, candidateMatch.matchedText)
                ADD newMarker TO markersOut
            ENDIF
        NEXT candidateMatch
        CALL SortList(markersOut, "by yPos")
        RETURN fullText, ocrWordData, markersOut
    END
END PROCEDURE

FUNCTION GetYPositionForNumberFromOCRWordData(ocrData, numStr) RETURNS Integer
    BEGIN
        FOR EACH word IN ocrData.words
            IF StartsWith(word.text, numStr) THEN RETURN word.top_y
        NEXT word
        RETURN 0
    END
END FUNCTION

FUNCTION FilterAndSequenceMarkers(allMrks, startNum) RETURNS List OF Marker
    BEGIN
        sortedMrks <- SortListByPageThenY(allMrks)
        acceptedMrks <- NEW List OF Marker
        lastNum <- startNum - 1

        FOR EACH currMrk IN sortedMrks
            IF IsMarkerYearLike(currMrk) THEN CONTINUE FOR
            IF IsMarkerDuplicateOrTooCloseToPrevious(currMrk, acceptedMrks) THEN CONTINUE FOR

            isFirst <- (currMrk.num = startNum AND lastNum = startNum - 1)
            followsSeq <- (currMrk.num > lastNum AND (currMrk.num - lastNum) <= MAX_JUMP_IN_SEQUENCE)

            IF isFirst OR followsSeq THEN
                ADD currMrk TO acceptedMrks
                lastNum <- currMrk.num
            ENDIF
        NEXT currMrk
        RETURN acceptedMrks
    END
END FUNCTION

PROCEDURE AddVirtualEndOfDocumentMarker(mrkList, pageImgs, pageTxts)
    BEGIN
        IF IsEmpty(mrkList) THEN RETURN
        lastMrk <- GetLastElement(mrkList)
        pageH <- pageImgs[lastMrk.page].height
        textL <- Length(pageTxts[lastMrk.page])
        virtualMrk <- NEW Marker(-1, lastMrk.page, pageH + 1000, textL + 1000, "EndOfDoc")
        ADD virtualMrk TO mrkList
    END
END PROCEDURE

PROCEDURE CropAndCombineQuestionSegments(currQ, nextQ, allImgs, allTxts) RETURNS Image, String
    BEGIN
        combArr <- NULL; combTxt <- ""
        FOR pIdx FROM currQ.page TO nextQ.page
            imgToCrop <- allImgs[pIdx]; txtToExtract <- allTxts[pIdx]
            yStart <- IF pIdx = currQ.page THEN currQ.yPos - OCR_OFFSET_TOP ELSE 0
            yEnd <- IF pIdx = nextQ.page THEN nextQ.yPos - OCR_OFFSET_BOTTOM ELSE imgToCrop.height
            yStart <- Max(0, yStart); yEnd <- Min(imgToCrop.height, Max(yEnd, yStart + 1))

            IF yStart < yEnd THEN
                croppedSeg <- CropImage(imgToCrop, 0, yStart, imgToCrop.width, yEnd - yStart)
                processedSegArr <- ConvertImageToArray(RemoveLargeWhiteBlocksFromImage(croppedSeg))
                IF combArr IS NULL THEN combArr <- processedSegArr
                ELSE combArr <- VStackImageArraysWithPadding(combArr, processedSegArr, PADDING_PIXELS)
                ENDIF
            ENDIF

            tStart <- IF pIdx = currQ.page THEN currQ.textStart ELSE 0
            tEnd <- IF pIdx = nextQ.page THEN nextQ.textStart ELSE Length(txtToExtract)
            tStart <- Max(0, Min(tStart, Length(txtToExtract)))
            tEnd <- Max(tStart, Min(tEnd, Length(txtToExtract)))
            txtSeg <- Substring(txtToExtract, tStart, tEnd - tStart)

            IF IsNotEmpty(TRIM(txtSeg)) THEN
                IF IsNotEmpty(combTxt) THEN combTxt <- combTxt + "\n\n"
                combTxt <- combTxt + TRIM(txtSeg)
            ENDIF
        NEXT pIdx
        finalImg <- IF combArr IS NOT NULL THEN ConvertArrayToImage(combArr) ELSE NULL
        RETURN finalImg, CleanExcessiveNewlines(combTxt)
    END
END PROCEDURE

FUNCTION RemoveLargeWhiteBlocksFromImage(imgIn) RETURNS Image
    BEGIN
        IF imgIn IS NULL OR imgIn.height = 0 THEN RETURN imgIn
        imgArr <- ConvertImageToArray(imgIn)
        outRows <- NEW List OF ImageRow
        consecutiveWhiteRows <- 0
        FOR EACH row IN GetRowsFromArray(imgArr)
            IF IsRowMostlyWhite(row, 245) THEN
                consecutiveWhiteRows <- consecutiveWhiteRows + 1
            ELSE
                IF consecutiveWhiteRows >= WHITESPACE_THRESHOLD_FOR_REMOVAL THEN
                    FOR k FROM 0 TO REPLACEMENT_WHITESPACE_ROWS - 1
                        ADD CreateWhiteRow(imgIn.width) TO outRows
                    NEXT k
                ELSE
                    ADD PreviousNRows(imgArr, row.index, consecutiveWhiteRows) TO outRows
                ENDIF
                consecutiveWhiteRows <- 0
                ADD row TO outRows
            ENDIF
        NEXT row
        IF consecutiveWhiteRows >= WHITESPACE_THRESHOLD_FOR_REMOVAL THEN
             FOR k FROM 0 TO REPLACEMENT_WHITESPACE_ROWS - 1
                 ADD CreateWhiteRow(imgIn.width) TO outRows
             NEXT k
        ELSE ADD PreviousNRows(imgArr, GetArrayHeight(imgArr), consecutiveWhiteRows) TO outRows
        ENDIF
        IF IsEmpty(outRows) THEN RETURN imgIn
        RETURN ConvertRowsToImage(outRows)
    END
END FUNCTION

PROCEDURE SaveQuestionContentToFiles(folder, qNum, txt, img)
    BEGIN
        txtFilePath <- ConcatenatePath(folder, "question_", qNum, ".txt")
        CALL WriteTextToFile(txtFilePath, txt)
        IF img IS NOT NULL AND img.height > 0 THEN
            imgFilePath <- ConcatenatePath(folder, "question_", qNum, ".png")
            CALL SaveImageToFile(img, imgFilePath)
        ENDIF
    END
END PROCEDURE

FUNCTION LoadClassificationRulesFromCSV(csvPath) RETURNS List OF ClassifierRule
    BEGIN
        rules <- NEW List OF ClassifierRule
        file <- OpenFileForReading(csvPath)
        IF file IS NULL THEN RETURN rules
        CALL SkipCsvHeader(file)
        WHILE HasMoreRows(file)
            row <- ReadNextCsvRow(file)
            IF IsValidClassifierCsvRow(row) THEN
                newRule <- NEW ClassifierRule
                newRule.module <- ConvertStringToInteger(row[0])
                newRule.iq <- ConvertStringToInteger(row[1])
                newRule.keywords <- ExtractKeywordsFromCsvRow(row, 2)
                ADD newRule TO rules
            ENDIF
        ENDWHILE
        CALL CloseFile(file)
        RETURN rules
    END
END FUNCTION

PROCEDURE ClassifyQuestionText(txt, ruleList) RETURNS Integer, Integer, List OF String
    BEGIN
        qWords <- ExtractUniqueWords(ToLower(txt))
        IF IsEmpty(qWords) THEN RETURN NULL, NULL, NEW List OF String
        bestMod <- NULL; bestIq <- NULL; maxOverlap <- 0; bestKws <- NEW List OF String

        FOR EACH rule IN ruleList
            matchedKws <- GetKeywordOverlap(qWords, rule.keywords)
            currentOverlap <- Length(matchedKws)
            IF currentOverlap > maxOverlap THEN
                maxOverlap <- currentOverlap; bestMod <- rule.module; bestIq <- rule.iq; bestKws <- matchedKws
            ELSE IF currentOverlap = maxOverlap AND maxOverlap > 0 THEN
                IF IsBetterTieBreak(rule.module, rule.iq, bestMod, bestIq) THEN
                     bestMod <- rule.module; bestIq <- rule.iq; bestKws <- matchedKws
                ENDIF
            ENDIF
        NEXT rule
        IF maxOverlap > 0 THEN RETURN bestMod, bestIq, bestKws
        ELSE RETURN NULL, NULL, NEW List OF String
        ENDIF
    END
END PROCEDURE

PROCEDURE SetupDatabase(dbPath)
    BEGIN
        CALL EnsureDirectoryExists(GetDirectoryFromPath(dbPath))
        conn <- ConnectToDatabase(dbPath)
        IF conn IS NULL THEN RETURN
        sqlPapers <- "CREATE TABLE IF NOT EXISTS papers (...)"
        CALL ExecuteSqlNonQuery(conn, sqlPapers)
        sqlQuestions <- "CREATE TABLE IF NOT EXISTS questions (...)"
        CALL ExecuteSqlNonQuery(conn, sqlQuestions)
        CALL CloseDatabaseConnection(conn)
    END
END PROCEDURE

FUNCTION ParseFileNameToMetadata(fName) RETURNS PaperMeta
    BEGIN
        baseName <- GetFileNameWithoutExtension(fName)
        parts <- SplitString(baseName, "-")
        metaOut <- NEW PaperMeta
        IF Length(parts) >= 4 THEN
            metaOut.creator <- parts[0]; metaOut.subject <- parts[1]; metaOut.year <- parts[2]; metaOut.task <- JoinString(Sublist(parts, 3), "-")
        ELSE -- Simplified fallback logic
            metaOut.creator <- "Unknown"; metaOut.subject <- "Unknown"; metaOut.year <- "Unknown"; metaOut.task <- baseName
        ENDIF
        RETURN metaOut
    END
END FUNCTION

PROCEDURE SavePaperAndQuestionsToDatabase(dbPath, pMeta, qDetailsList)
    BEGIN
        conn <- ConnectToDatabase(dbPath)
        IF conn IS NULL THEN RETURN
        CALL BeginDatabaseTransaction(conn)
        paperId <- InsertOrGetPaperId(conn, pMeta)
        IF paperId IS NULL THEN
            CALL RollbackDatabaseTransaction(conn); CALL CloseDatabaseConnection(conn); RETURN
        ENDIF
        qsToIns <- NEW List
        FOR EACH qDet IN qDetailsList
            ADD (paperId, qDet.qNum, qDet.module, qDet.iq, qDet.matchedKeywords) TO qsToIns
        NEXT qDet
        IF IsNotEmpty(qsToIns) THEN
            CALL BatchInsertQuestions(conn, qsToIns)
        ENDIF
        CALL CommitDatabaseTransaction(conn); CALL CloseDatabaseConnection(conn)
    END
END PROCEDURE