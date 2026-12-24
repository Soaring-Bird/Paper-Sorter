```mermaid
graph TD
    A((Start: Process Filtered Question Marker Pair (current_q, next_q))) --> B{Iterate Pages for Question (start_p to end_p)?};
    B -- Yes --> C{Page Index Valid (within image list bounds)?};
    B -- No / All Pages Done --> Z_Combine((Combine All Segments & Finalize));

    C -- No --> B; %% Skip invalid page, go to next

    C -- Yes --> D{Determine Crop Y-Coordinates (y0, y1)};
    D --> D1{Is this the FIRST page of the question segment (p_idx == start_p)?};
    D1 -- Yes --> D2[Set y0 = current_q.y_position - offset_top];
    D1 -- No --> D2[Set y0 = 0 (top of page)];
    D2 --> D3{Is this the LAST page of the question segment (p_idx == end_p)?};
    D3 -- Yes --> D4{Is next_q marker valid (not dummy end)?};
    D4 -- Yes --> D5[Set y1 = next_q.y_position - offset_bot];
    D4 -- No --> D5[Set y1 = page_height + offset_bot (effectively page bottom)];
    D3 -- No --> D5[Set y1 = page_height (full current page)];
    D5 --> E{Is Crop Region Valid (y0 < y1)?};

    E -- No --> F_Img[Skip Image Cropping for this Page Segment];
    E -- Yes --> G[Crop Image (0, y0, width, y1)];
    G --> H{Cropped Image Has Content (height > 0, width > 0)?};
    H -- No --> F_Img;
    H -- Yes --> I[Process Image: Remove White Blocks];
    I --> J{Processed Image Still Has Content?};
    J -- No --> F_Img;
    J -- Yes --> K{Convert Image to Grayscale Array};
    K --> L{Combine Image Array with Previous Segments?};
    L -- First Segment --> M[Initialize Combined Image Array = Current Processed Array];
    L -- Subsequent Segment --> N[Pad Arrays to Max Width & Vertically Stack with Padding];
    M --> F_Img;
    N --> F_Img;
    F_Img --> O{Determine Text Extraction Indices (t_start, t_end)};

    O --> O1{Is this the FIRST page of the question segment (p_idx == start_p)?};
    O1 -- Yes --> O2[Set t_start = current_q.text_start];
    O1 -- No --> O2[Set t_start = 0 (start of page text)];
    O2 --> O3{Is this the LAST page of the question segment (p_idx == end_p)?};
    O3 -- Yes --> O4{Is next_q marker valid (not dummy end)?};
    O4 -- Yes --> O5[Set t_end = next_q.text_start];
    O4 -- No --> O5[Set t_end = end of page text];
    O3 -- No --> O5[Set t_end = end of current page text];
    O5 --> P{Extract Text Segment from Page Text [t_start:t_end]};
    P --> Q{Text Segment Non-Empty?};
    Q -- Yes --> R[Append Segment to Question Text (with newlines if needed)];
    Q -- No --> R;
    R --> B; %% Go to next page in segment

    Z_Combine --> ZA[Convert Combined Numpy Image Array to PIL Image];
    ZA --> ZB[Clean Up Excessive Newlines in Combined Question Text];
    ZB --> ZC((Combined Image & Text Ready for Question));

    ZC --> Cls_A{Start Classification: Is Combined Question Text Non-Empty?};
    Cls_A -- No --> Cls_End_None[End Classification: No Match (None)];
    Cls_A -- Yes --> Cls_B[Preprocess Text: Lowercase, Find Words];
    Cls_B --> Cls_C{Iterate Through Classifier Rules (module, iq, keywords)?};
    Cls_C -- Yes, Next Rule --> Cls_D[Find Keyword Overlap between Question Words & Rule Keywords];
    Cls_D --> Cls_E{Current Overlap > Max Overlap Found So Far?};
    Cls_E -- Yes --> Cls_F[Update Best Match = Current Rule; Update Max Overlap; Store Matched Keywords];
    Cls_F --> Cls_C;
    Cls_E -- No --> Cls_G{Overlap == Max Overlap AND Current Rule is "Smaller" (Tie-Breaker)?};
    Cls_G -- Yes --> Cls_F;
    Cls_G -- No --> Cls_C;
    Cls_C -- No / All Rules Done --> Cls_H{Was Any Match Found (Max Overlap > 0)?};
    Cls_H -- Yes --> Cls_End_Match[End Classification: Return Best Match (module, iq) & Matched Keywords];
    Cls_H -- No --> Cls_End_None;

    %% Styling
    classDef decision fill:#f9f,stroke:#333,stroke-width:2px;
    class B,C,D1,D3,D4,E,H,J,L,O1,O3,O4,Q,Cls_A,Cls_C,Cls_E,Cls_G,Cls_H decision;

    classDef process fill:#9cf,stroke:#333,stroke-width:2px;
    class D,D2,D5,G,I,K,M,N,O,O2,O5,P,R,ZA,ZB,Cls_B,Cls_D,Cls_F process;

    classDef terminal fill:#ccf,stroke:#333,stroke-width:2px;
    class A,Z_Combine,ZC,Cls_End_None,Cls_End_Match terminal;

    classDef skip fill:#lightgrey,stroke:#333,stroke-width:1px;
    class F_Img skip;
```